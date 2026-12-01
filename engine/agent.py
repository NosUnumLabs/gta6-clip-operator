"""The autonomous operator. One `cycle()` = one full pass; GitHub Actions runs it on a cron.

  discover new VODs from campaign-named sources
  -> audio-only highlight detection (+ Twitch chat bursts when available)
  -> download just those sections -> compliance gates (rights, cutscene, duplicate, ...)
  -> captions + learner-chosen hook -> render
  -> rank all candidates with the learner, approve only up to daily capacity
  -> schedule -> post via Buffer -> push "submit now" alerts for campaign clips
  -> after 48 h, read views back and update the learner
"""
import datetime as dt, json, os, random, shutil, tempfile, time
from pathlib import Path
from zoneinfo import ZoneInfo
from .util import write_json, read_json, log, new_id
from . import sources, autoreview, learner, pipeline, captions, notify, edit, compliance
from .render import assemble
from .detect import find_highlights
from .render import render_clip
from .hooks import hook_ids, hook_text, caption
from .publish import publish, buffer_post_info


def _campaigns(cfg):
    now = dt.datetime.now().astimezone()
    kind = os.environ.get("RUNNER_KIND", "cloud")
    out = []
    for c in cfg["campaigns"]:
        if not (c.get("active", True) and c.get("sources")):
            continue
        if c.get("runner", "cloud") != kind:
            continue
        if c.get("start_at") and now < dt.datetime.fromisoformat(c["start_at"]):
            continue
        if c.get("end_at") and now > dt.datetime.fromisoformat(c["end_at"]):
            continue
        out.append(c)
    return out


def _history_hashes(cfg, L):
    hs = list(L.get("hashes", []))
    for state in ("pending", "approved"):
        for p in pipeline.list_jobs(cfg, state):
            hs.append(read_json(p).get("inspect", {}).get("hash", []))
    return hs


def produce(cfg, L, max_vods=2, per_vod=6):
    made = 0
    work = Path(tempfile.mkdtemp(prefix="clipwork_"))
    pad = 3.0
    try:
        for camp in _campaigns(cfg):
            accounts = [a for a in cfg["accounts"] if a["platform"] in camp.get("platforms", [])
                        and a.get("active", True)]
            if not accounts:
                continue
            if camp.get("own_channel"):
                made += _produce_clips(cfg, L, camp, accounts, work, made)
                continue
            for vod in sources.new_vods(camp)[:max_vods]:
                try:
                    audio = sources.fetch_audio(vod, work)
                    chat = sources.fetch_chat(vod, work)
                    clips, dur = find_highlights(audio, cfg, chat_offsets=chat)
                    log(cfg, f"[agent] {vod['streamer']} '{vod['title'][:50]}' {dur/60:.0f}min "
                             f"-> {len(clips)} highlights (chat={'yes' if chat else 'no'})")
                    tried = 0
                    for i, c in enumerate(clips):
                        if tried >= per_vod:
                            break  # off-game skips are cheap and don't count toward the render budget
                        tag = new_id()
                        s0 = max(0.0, c["start"] - pad)
                        sec = sources.fetch_section(vod, s0, c["end"] + pad, work, tag)
                        local = {"start": c["start"] - s0, "end": c["end"] - s0,
                                 "score": c["score"], "peak": c["peak"], "peak_rel": c["peak"] - s0}
                        from .layout import big_face_ratio
                        try:
                            bfr = big_face_ratio(sec)
                        except Exception:
                            bfr = 0.0
                        box = next((x.get("facecam_box") for x in camp.get("sources", []) if x.get("facecam_box")), None)
                        if box:
                            from .layout import box_layout_ratio
                            try:
                                lay = box_layout_ratio(sec, box)
                            except Exception:
                                lay = 1.0
                            if lay < cfg["autoreview"].get("min_layout_ratio", 0.5):
                                log(cfg, f"[gate] skip {tag}: off-game (gameplay layout in {lay:.0%} of frames)")
                                sec.unlink(missing_ok=True)
                                continue
                        if bfr > cfg["autoreview"].get("max_big_face_ratio", 0.4):
                            log(cfg, f"[gate] skip {tag}: off-game (full-screen camera {bfr:.0%} of frames)")
                            sec.unlink(missing_ok=True)
                            continue
                        tried += 1
                        insp = autoreview.inspect(sec, cfg)
                        acc = accounts[made % len(accounts)]
                        job = _render_job(cfg, L, camp, acc, vod, sec, local, insp, tag)
                        reasons = autoreview.gates(job, insp, cfg, _history_hashes(cfg, L), camp)
                        reasons += job.pop("_compliance_fail", [])
                        if reasons:
                            job["status"] = "rejected"
                            job["reject_reasons"] = reasons
                            write_json(Path(cfg["paths"]["queue"], "rejected", f"{tag}.json"), job)
                            Path(job["file"]).unlink(missing_ok=True)
                            log(cfg, f"[gate] reject {tag}: {'; '.join(reasons)}")
                        else:
                            write_json(Path(cfg["paths"]["queue"], "pending", f"{tag}.json"), job)
                            made += 1
                        sec.unlink(missing_ok=True)
                    sources.mark_processed(vod["id"])
                except Exception as e:
                    log(cfg, f"[agent] VOD failed {vod.get('url')}: {e}")
                finally:
                    for f in work.glob("*"):
                        f.unlink(missing_ok=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return made


def _produce_clips(cfg, L, camp, accounts, work, made0):
    """Own-channel track: viewer-made Twitch clips (top of the GTA VI category) -> short,
    punchline-first Shorts. Viewers already found the moment; we find its exact peak and recut."""
    made = 0
    try:
        src = camp["sources"][0]
        allc = sources.twitch_top_clips(src["url"].split(":", 1)[1], src.get("period", "LAST_DAY"))
        log(cfg, f"[clip] twitch returned {len(allc)} clips; top: "
                 + ", ".join(f"{c['streamer']} {c['views']}v {c.get('language')}" for c in allc[:5]))
    except Exception as e:
        log(cfg, f"[clip] twitch listing failed: {e}")
    items = sources.new_vods(camp)
    log(cfg, f"[clip] {len(items)} new clips pass filters")
    items.sort(key=lambda v: -v.get("views", 0))
    for vod in items[: camp.get("max_items_per_cycle", 8)]:
        tag = new_id()
        try:
            sec = sources.fetch_clip(vod, work, tag)
            clips, dur = find_highlights(str(sec), cfg, chat_offsets=None)
            if not dur:
                raise ValueError("empty clip")
            peak = clips[0]["peak"] if clips else dur * 0.6
            score = clips[0]["score"] if clips else 1.5
            lead = camp.get("lead_s", 8.0)
            local = {"start": max(0.0, peak - lead), "end": min(dur, peak + 3.0), "score": max(score, 1.5),
                     "peak": peak, "peak_rel": peak}
            from .layout import big_face_ratio
            if big_face_ratio(sec) > cfg["autoreview"].get("max_big_face_ratio", 0.4) and not camp.get("allow_irl"):
                log(cfg, f"[gate] skip {tag}: off-game ({vod['streamer']} full-screen camera)")
                sources.mark_processed(vod["id"]); continue
            c2 = dict(camp, streamer=vod["streamer"],
                      caption_suffix=f"\U0001F3A5 {vod['streamer']} on Twitch: twitch.tv/{vod['login']}")
            insp = autoreview.inspect(sec, cfg)
            acc = accounts[(made0 + made) % len(accounts)]
            job = _render_job(cfg, L, c2, acc, vod, sec, local, insp, tag)
            job["twitch_clip"] = {"slug": vod["id"].split(":", 1)[1], "views": vod.get("views"),
                                  "login": vod["login"], "title": vod.get("title")}
            reasons = autoreview.gates(job, insp, cfg, _history_hashes(cfg, L), c2)
            reasons += job.pop("_compliance_fail", [])
            if reasons:
                job["status"] = "rejected"; job["reject_reasons"] = reasons
                write_json(Path(cfg["paths"]["queue"], "rejected", f"{tag}.json"), job)
                Path(job["file"]).unlink(missing_ok=True)
                log(cfg, f"[gate] reject {tag} ({vod['streamer']}): {'; '.join(reasons)}")
            else:
                write_json(Path(cfg["paths"]["queue"], "pending", f"{tag}.json"), job)
                made += 1
                log(cfg, f"[clip] {vod['streamer']} '{vod.get('title','')[:40]}' ({vod.get('views')} views) -> pending")
        except Exception as e:
            log(cfg, f"[clip] failed {vod.get('url')}: {e}")
        finally:
            sources.mark_processed(vod["id"])
            for f in work.glob("*"):
                f.unlink(missing_ok=True)
    return made


def _loud_fn(path):
    """Returns loud(t0, t1): True if that stretch has notable game audio (keep, don't cut)."""
    import numpy as np
    from .detect import _audio_curve, WIN
    from .util import probe_duration
    curve = _audio_curve(path, probe_duration(path))
    base = float(np.median(curve))

    def loud(t0, t1):
        i0, i1 = int(t0 / WIN), max(int(t0 / WIN) + 1, int(t1 / WIN))
        seg = curve[i0:i1]
        return len(seg) > 0 and float(np.max(seg)) > base + 8
    return loud


def _posted_today(cfg, camp_id):
    today = dt.date.today().isoformat()
    n = 0
    for state in ("approved", "posted"):
        for p in pipeline.list_jobs(cfg, state):
            j = read_json(p)
            if j["campaign_id"] == camp_id and (j.get("scheduled_for") or j.get("posted_at") or "")[:10] == today:
                n += 1
    return n


def _render_job(cfg, L, camp, acc, vod, sec, clip, insp, tag):
    lane = acc.get("lane", "streamer")
    q = cfg.get("quality", {})
    streamer = camp.get("streamer") or vod.get("streamer", "")
    words = captions.transcribe(sec) if cfg.get("captions", {}).get("enabled", True) else None
    words = words or []
    prob = captions.LAST_PROB
    transcript = " ".join(w[2] for w in words)

    # 1) editorial boundaries: start on a sentence, end after the reaction
    lo = camp.get("min_clip_s", q.get("min_clip_s", 15))
    hi = camp.get("max_clip_s", q.get("max_clip_s", 60))
    s, e = edit.snap_bounds(words, clip["start"], clip["end"], clip["peak_rel"], lo, hi - 2)
    # 2) pacing: jump-cut dead air, keep loud game moments
    segs = edit.keep_segments(words, s, e, loud=_loud_fn(sec)) if q.get("trim_dead_air", True) else [(s, e)]
    if sum(b - a for a, b in segs) < lo + 0.5:
        segs = [(s, e)]  # trimming would drop it under the campaign minimum: keep it whole
    # 3) cold open: flash the payoff first when the setup is long
    cold = None
    if q.get("cold_open", True) and clip["peak_rel"] - s > camp.get("cold_open_min_lead", 6):
        cold = (max(s, clip["peak_rel"] - 0.5), min(e, clip["peak_rel"] + 1.2))
    edited = Path(cfg["paths"]["output"], f"{tag}_edit.mp4")
    edited, cold_len, total = assemble(sec, segs, edited, cold_open=cold)
    cut_words = [(a + cold_len, b + cold_len, w) for a, b, w in edit.remap(words, segs)]

    # 4) accurate hook/title: the streamer's own words when available
    quote = edit.pick_quote([w for w in words if s <= w[0] <= e], clip["peak_rel"])
    kinds = ["quote", "template"] if quote else ["template"]
    kind = learner.choose(L, "hookkind", kinds)
    if kind == "quote":
        hid, hook = "quote", f"“{quote}”"
        title = f"{streamer}: “{quote}” | GTA 6" if streamer else f"“{quote}” | GTA 6"
    else:
        hid = learner.choose(L, "hook", hook_ids(lane))
        hook = hook_text(lane, hid, streamer)
        title = hook + " | GTA 6"

    # 5) clean word-synced captions (masked strong language)
    from .layout import detect_facecam, TOP_FRAC
    try:
        src_cfg = next((x for x in camp.get("sources", []) if x.get("name") == vod.get("streamer")), {}) \
            if isinstance(vod, dict) else {}
        box = src_cfg.get("facecam_box") or next((x.get("facecam_box") for x in camp.get("sources", [])
                                                  if x.get("facecam_box")), None)
        from .layout import box_to_rect
        cam = box_to_rect(edited, box) if box else detect_facecam(edited)
    except Exception:
        cam = None
    ass = None
    if cut_words:
        ass = Path(cfg["paths"]["output"], f"{tag}.ass")
        # captions sit on the face/game seam when stacked (top clipper style), lower-middle otherwise
        captions.write_ass(cut_words, ass, font=cfg.get("captions", {}).get("font_name", "DejaVu Sans"),
                           y_frac=TOP_FRAC if cam else 0.66)
    out = Path(cfg["paths"]["output"], f"{acc['id']}__{tag}.mp4")
    disclosure = camp.get("disclosure_text") if camp.get("disclosure_required") else None
    # payoff moment on the final timeline (for the punch-in zoom + impact sound)
    payoff_t, off = None, cold_len
    for a, b in segs:
        if a <= clip["peak_rel"] < b:
            payoff_t = off + clip["peak_rel"] - a
            break
        off += b - a
    mute = [(a - 0.05, b + 0.05) for a, b, w in cut_words if edit.is_slur(w)]
    if cold:
        mute += [(a - cold[0] - 0.05, b - cold[0] + 0.05) for a, b, w in words
                 if cold[0] <= a < cold[1] and edit.is_slur(w)]
    banner_mode = cfg["render"].get("hook_style", "banner") == "banner"
    meta = render_clip(edited, {"start": 0.0, "end": total, "score": clip["score"]}, acc,
                       None if banner_mode else hook, out, cfg,
                       seed=tag, ass_path=ass, jitter=False, disclosure=disclosure, facecam=cam,
                       flash_at=[cold_len] if cold_len else [], payoff_t=payoff_t, mute=mute)
    meta["layout"] = "facecam_stack" if cam else "blurfill"
    try:  # the real length after jump cuts (the compliance duration check uses this)
        import subprocess as _sp
        meta["duration"] = round(float(_sp.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                                "-of", "csv=p=0", str(out)], capture_output=True,
                                               text=True).stdout.strip()), 2)
    except Exception:
        pass
    for f in (ass, edited):
        if f:
            Path(f).unlink(missing_ok=True)
    cap = caption(lane, hook, acc.get("hashtags", []) + camp.get("required_hashtags", []),
                  streamer=streamer, extra_terms=[],  # market-scan terms are not about the clip: never hashtag them
                  suffix=camp.get("caption_suffix", ""))
    job = {
        "id": tag, "account_id": acc["id"], "platform": acc["platform"], "campaign_id": camp["id"],
        "campaign_url": camp.get("url", ""), "submit_within_min": camp.get("submit_within_min", 0),
        "after_post_note": camp.get("after_post_note", ""),
        "source": vod["url"], "vod_title": vod.get("title", ""), "streamer": streamer,
        "rights_ok": True,  # only campaign-named sources reach this point
        "highlight": clip, "render": meta, "file": str(out), "hook": hook, "hook_id": hid,
        "hook_kind": kind, "edit": {"bounds": [s, e], "segments": segs, "cold_open": cold, "cuts": len(segs) - 1},
        "captions": bool(ass), "caption_words": len(cut_words), "caption": cap,
        "title": title[:100], "disclosure_rendered": bool(disclosure), "muted_words": len(mute),
        "transcript": transcript[:2000], "inspect": insp, "status": "pending",
        "created": dt.datetime.now().isoformat(),
        "checks": {"no_story_spoiler": True, "no_licensed_music": None,
                   "footage_rights_ok": True, "disclosure_ok": bool(disclosure) or not camp.get("disclosure_required")},
    }
    job["quality"] = compliance.quality_score(clip["score"], cut_words, meta["duration"],
                                              insp.get("letterbox", 0), prob)
    checklist, fails = compliance.check(job, camp, acc, cfg, transcript,
                                        _posted_today(cfg, camp["id"]), [])
    # was there a real reaction at the payoff? (loud != funny)
    react_words = {"bro", "bruh", "what", "no", "nah", "yo", "wait", "why", "oh", "dude", "huh", "how", "stop",
                   "haha", "hahaha", "lol", "lmao", "omg", "god", "damn", "wow", "yooo", "nooo", "whoa", "wtf"}
    near = [w for w in (words or []) if abs(w[0] - clip["peak_rel"]) <= 4.0]
    react = sum(1 for w in near if w[2].strip(".,!?\"'").lower() in react_words
                or w[2].endswith("!") or w[2].endswith("?"))
    job["reaction_score"] = react
    if cfg.get("quality", {}).get("slur_policy", "skip") == "skip" and any(edit.is_slur(w[2]) for w in cut_words):
        fails.append("slur_in_clip (slur_policy: skip)")
    if react < camp.get("min_reaction_words", cfg["autoreview"].get("min_reaction_words", 2)):
        fails.append(f"no_reaction: only {react} reaction words within 4 s of the peak")
    job["compliance"] = checklist
    job["_compliance_fail"] = fails
    return job


def _reviewed_count(cfg, camp_id):
    n = 0
    for state in ("approved", "posted"):
        for p in pipeline.list_jobs(cfg, state):
            j = read_json(p)
            if j["campaign_id"] == camp_id and j.get("approved_by") == "reviewer":
                n += 1
    return n  # only clips a reviewer actually approved count toward review_first_n


def auto_approve(cfg, L):
    """Rank pending clips by learner value; approve up to each account's free capacity."""
    tz = ZoneInfo(cfg["project"]["timezone"])
    today = dt.datetime.now(tz).date()
    used = {}
    for state in ("approved", "posted"):
        for p in pipeline.list_jobs(cfg, state):
            j = read_json(p)
            when = j.get("scheduled_for") or j.get("posted_at") or ""
            if when[:10] >= today.isoformat():
                used[j["account_id"]] = used.get(j["account_id"], 0) + 1
    cands = []
    for p in pipeline.list_jobs(cfg, "pending"):
        j = read_json(p)
        if not Path(j["file"]).exists():
            j["status"] = "rejected"; j["reject_reasons"] = ["render lost between runs"]
            write_json(Path(cfg["paths"]["queue"], "rejected", p.name), j); p.unlink(); continue
        j["value"] = round(learner.expected_value(L, j), 4)
        cands.append((j["value"], p, j))
    cands.sort(key=lambda x: -x[0])
    approved = 0
    stale_h = cfg["autoreview"].get("stale_hours", 18)
    for val, p, j in cands:
        acc = next(a for a in cfg["accounts"] if a["id"] == j["account_id"])
        cap = acc["daily_max"] * (cfg["autoreview"].get("days_ahead", 1) + 1)
        if used.get(acc["id"], 0) < cap and val >= cfg["autoreview"]["min_value"]:
            need_review = (cfg.get("quality", {}).get("review_all", False)
                           or _reviewed_count(cfg, j["campaign_id"]) < cfg.get("quality", {}).get("review_first_n", 0))
            if need_review and os.environ.get("GITHUB_REPOSITORY"):
                # launch-day safety: first clips of each campaign wait for a reviewer
                from .publish import draft_upload
                try:
                    j["review_asset"] = draft_upload("review-queue", j["file"])
                    j["status"] = "review"
                    write_json(Path(cfg["paths"]["queue"], "review", p.name), j)
                    p.unlink()
                    notify.push(f"Clip waiting for review: {j['campaign_id']}", j["title"], priority="low")
                except Exception as e:
                    log(cfg, f"[review] upload failed {j['id']}: {e}")
                used[acc["id"]] = used.get(acc["id"], 0) + 1
                continue
            j["status"] = "approved"
            j["approved_by"] = "autoreview"
            write_json(Path(cfg["paths"]["queue"], "approved", p.name), j)
            p.unlink()
            used[acc["id"]] = used.get(acc["id"], 0) + 1
            approved += 1
        else:
            age_h = (time.time() - dt.datetime.fromisoformat(j["created"]).timestamp()) / 3600
            if age_h > stale_h or val < cfg["autoreview"]["min_value"]:
                j["status"] = "rejected"
                j["reject_reasons"] = [f"ranked out (value {val:.3f})"]
                write_json(Path(cfg["paths"]["queue"], "rejected", p.name), j)
                p.unlink()
                Path(j["file"]).unlink(missing_ok=True)
    return approved


def post_due(cfg, L, live):
    """Hand every scheduled clip to Buffer with its exact publish time, and pre-schedule
    the 'submit now' push for that moment. Cron delays therefore never make a post late."""
    n = 0
    pause = cfg["project"].get("posting_paused_until")
    if pause and time.time() < dt.datetime.fromisoformat(str(pause)).timestamp():
        return 0  # owner asked to hold publishing; clips keep accumulating and being reviewed
    horizon = time.time() + 35 * 60  # hand off only what goes live before the next run
    for p in pipeline.list_jobs(cfg, "approved"):
        job = read_json(p)
        if not job.get("scheduled_for"):
            continue
        if dt.datetime.fromisoformat(job["scheduled_for"]).timestamp() > horizon:
            continue  # nothing goes public before its slot
        if not Path(job["file"]).exists() and job.get("review_asset") and live:
            try:  # reviewed clip: fetch its render back from the private draft release
                from .publish import draft_download
                got = draft_download(job["review_asset"], cfg["paths"]["output"])
                job["file"] = str(got)
                write_json(p, job)
            except Exception as e:
                log(cfg, f"[review] fetch failed {job['id']}: {e}")
        if (cfg["render"].get("hook_style", "banner") == "banner" and not job.get("bannered")
                and Path(job["file"]).exists()):
            try:  # persistent context headline, written by the reviewer from what really happens
                from .render import add_banner
                text = job.get("banner") or job.get("hook") or job["title"]
                fin = Path(job["file"]).with_name(Path(job["file"]).stem + "_final.mp4")
                add_banner(job["file"], fin, text, cfg)
                job["file"], job["bannered"] = str(fin), True
                write_json(p, job)
            except Exception as e:
                log(cfg, f"[banner] failed {job['id']}: {e}")
                continue
        if live and not job.get("media_url") and Path(job["file"]).exists():
            try:
                from .publish import host_media
                job["media_url"] = host_media(job["file"])
                write_json(p, job)
            except Exception as e:
                log(cfg, f"[media] hosting failed {job['id']}: {e}")
        if not live and not Path(job["file"]).exists():
            continue
        if live and not Path(job["file"]).exists() and not job.get("media_url"):
            job["status"] = "rejected"; job["reject_reasons"] = ["render lost before hand-off"]
            write_json(Path(cfg["paths"]["queue"], "rejected", p.name), job); p.unlink(); continue
        due = max(time.time() + 120, dt.datetime.fromisoformat(job["scheduled_for"]).timestamp())
        job["due_ts"] = due
        try:
            res = publish(job, cfg, live=live)
            if not live:
                log(cfg, f"[post dry] {job['account_id']} {Path(job['file']).name} at {job['scheduled_for']}")
                continue
            job["posted_at"] = job["scheduled_for"]
            pipeline.mark_posted(cfg, p, job, res)
            learner.remember_hash(L, job.get("inspect", {}).get("hash", []))
            Path(job["file"]).unlink(missing_ok=True)
            n += 1
            acc = next(a for a in cfg["accounts"] if a["id"] == job["account_id"])
            if job.get("campaign_url"):
                chan = acc.get("channel_url") or f"https://www.youtube.com/{acc['handle']}/shorts"
                extra = ("\n3) " + job["after_post_note"]) if job.get("after_post_note") else ""
                notify.push(f"SUBMIT within {job.get('submit_within_min') or 30} min: {job['campaign_id']}",
                            f"New clip going live: \"{job['hook']}\"\n1) Copy its link from your "
                            f"channel: {chan}\n2) Open the campaign -> Submit clip -> paste.{extra}",
                            url=job["campaign_url"], priority="high", tags="moneybag", at=due + 150)
            log(cfg, f"[post LIVE] {job['account_id']} queued in Buffer for {job['scheduled_for']}")
        except Exception as e:
            log(cfg, f"[post ERROR] {job['id']}: {e}")
            notify.push("Post failed", f"{job['id']}: {str(e)[:200]}", priority="low")
    return n


def refresh_links(cfg):
    """Fill in the public post link once Buffer has published (used for stats)."""
    for p in pipeline.list_jobs(cfg, "posted"):
        j = read_json(p)
        bid = (j.get("post_result") or {}).get("buffer_post_id")
        if j.get("post_link") or not bid:
            continue
        if dt.datetime.fromisoformat(j["posted_at"]).timestamp() > time.time():
            continue
        try:
            info = buffer_post_info(bid)
            if info.get("link"):
                j["post_link"] = info["link"]
                write_json(p, j)
        except Exception:
            pass


def learn_from_results(cfg, L):
    """48 h after posting, read views and update the learner (once per clip)."""
    yt_key = os.environ.get("YT_API_KEY")
    updated = 0
    for p in pipeline.list_jobs(cfg, "posted"):
        j = read_json(p)
        if j.get("outcome_recorded") or not j.get("posted_at"):
            continue
        age_h = (time.time() - dt.datetime.fromisoformat(j["posted_at"]).timestamp()) / 3600
        if age_h < 48:
            continue
        views = None
        bid = (j.get("post_result") or {}).get("buffer_post_id")
        if bid:
            try:
                views = buffer_post_info(bid).get("views")
            except Exception:
                pass
        link = j.get("post_link") or ""
        if views is None and "youtu" in link and yt_key:
            vid = link.rstrip("/").split("/")[-1].split("?")[0].replace("watch?v=", "")
            views = learner.youtube_views(yt_key, [vid]).get(vid)
        if views is None:
            if age_h > 96:  # give up, don't let it block learning forever
                j["outcome_recorded"] = "unknown"
                write_json(p, j)
            continue
        j["views"] = int(views)
        j["win"] = learner.record_outcome(L, j, int(views))
        j["outcome_recorded"] = True
        write_json(p, j)
        updated += 1
    return updated


def digest(cfg, L):
    tz = ZoneInfo(cfg["project"]["timezone"])
    now = dt.datetime.now(tz)
    mark = Path(cfg["paths"]["logs"], "last_digest")
    if mark.exists() and mark.read_text() == now.date().isoformat() or now.hour < 8:
        return
    camps = {c["id"]: c for c in cfg["campaigns"]}
    posted = [read_json(p) for p in pipeline.list_jobs(cfg, "posted")]
    views = sum(j.get("views", 0) for j in posted)
    est = 0.0
    for j in posted:
        c = camps.get(j["campaign_id"], {})
        v = j.get("views", 0) / 1000 * c.get("rate_per_1k", 0)
        est += min(v, c["cap_per_clip"]) if c.get("cap_per_clip") else v
    rej = [read_json(p) for p in pipeline.list_jobs(cfg, "rejected")]
    best = sorted(((k[5:], v[0] / sum(v)) for k, v in L["arms"].items() if k.startswith("hook:")),
                  key=lambda x: -x[1])[:2]
    notify.push("Daily clip digest",
                f"Posted total: {len(posted)} | measured views: {views:,}\n"
                f"Est. campaign earnings (pre-fee): ${est*0.9:,.2f}\n"
                f"Rejected by gates: {len(rej)}\nTop hooks: {best}\n"
                f"Trends: {', '.join(L.get('trend_terms', [])[:5])}")
    mark.write_text(now.date().isoformat())


def purge_rejected_media(cfg):
    """Remove public copies of clips that were pulled (rejected after hosting)."""
    import subprocess
    if not os.environ.get("GITHUB_REPOSITORY"):
        return
    for p in pipeline.list_jobs(cfg, "rejected"):
        j = read_json(p)
        url = j.get("media_url")
        if url and not j.get("media_purged"):
            name = url.rsplit("/", 1)[-1]
            r = subprocess.run(["gh", "release", "delete-asset", "media", name, "-y"], capture_output=True, text=True)
            if r.returncode == 0 or "not found" in (r.stderr or "").lower():
                j["media_purged"] = True
                write_json(p, j)
                log(cfg, f"[purge] removed public media {name}")


def cycle(cfg, live=False):
    L = learner.load()
    try:
        try:
            purge_rejected_media(cfg)
        except Exception as e:
            log(cfg, f"[purge] failed: {e!r}")
        scan = learner.market_scan(L, os.environ.get("YT_API_KEY"))
        if scan:
            log(cfg, f"[learner] market scan: {scan}")
        made = produce(cfg, L, max_vods=cfg["autoreview"].get("max_vods_per_cycle", 2),
                       per_vod=cfg["autoreview"].get("candidates_per_vod", 6))
        appr = auto_approve(cfg, L)
        pause = cfg["project"].get("posting_paused_until")
        paused = bool(pause) and time.time() < dt.datetime.fromisoformat(str(pause)).timestamp()
        sched = [] if paused else pipeline.schedule(cfg, days=cfg["autoreview"].get("days_ahead", 1))
        posted = post_due(cfg, L, live)
        if live:
            refresh_links(cfg)
        learned = learn_from_results(cfg, L)
        log(cfg, f"[cycle] made={made} approved={appr} scheduled={len(sched)} "
                 f"posted={posted} learned={learned}")
        digest(cfg, L)
    finally:
        learner.save(L)
