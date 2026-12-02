# Reviewer notes

## 2026-11-22 run: 0 approved, 5 rejected
- 20261122-051914-774b0e REJECT: Off-game IRL/just-chatting footage (phone + second-stream screen, no GTA 6 gameplay); no clear moment/payoff; garbled Whisper transcript with race reference ('boy with black people') burned into captions - not sponsor-safe.
- 20261122-052113-342d91 REJECT: No game footage: streamer at desktop browsing a dashboard/chat; no moment, nothing happens; filler quote hook.
- 20261122-055621-9cde81 REJECT: Nudity: in-game shower scene with nude character on screen the whole clip - sexual content, not sponsor/YouTube safe. Also 14.1 s < campaign min 15 s.
- 20261122-055649-f64074 REJECT: No clear moment: static shot of player standing in front of NPC crowd, no setup->payoff, garbled transcript, filler quote hook ('Sure, oh man I got').
- 20261122-055738-49bb5a REJECT: No clear moment: tow-truck footage with no visible payoff by 5 s, weak opening (empty road), crude line ('shock my f****** nuts') captioned; payoff not discernible.
- SYSTEMIC: every highlight has start=3.0 and peak_rel 10-12 (looks like a fixed fallback window, not a detected moment) -> 4/5 clips have no payoff.
- SYSTEMIC: transcript_safe/compliance passed a nude shower scene and off-game desktop/IRL segments; no visual safety or gameplay-presence check. VOD title filter ('gta') lets in non-gameplay segments of GTA-titled streams.
- SYSTEMIC: layout=blurfill with small gameplay + tiny facecam, not the STYLE.md 50/50 split; review renders 774b0e/342d91 already have a hook headline burned in.

## 2026-11-23 run: 0 approved, 1 rejected
- 20261123-005831-c14391 REJECT: Off-game footage (TikTok LIVE phone screen + room cam, no GTA 6 gameplay); no setup->payoff, just shouting about a chatter; captions carry 'I don't give a f***, b****' - not sponsor-safe; filler template hook.
- SYSTEMIC (repeat of 11-22): still no gameplay-presence check - a 'GTA 6 STREAM' titled VOD's pre-game phone/IRL segment passed every compliance check; highlight again starts at 3.0 s (fallback window). Layout facecam_stack used Dom's whole webcam as 'facecam' and the phone screen as 'gameplay'.

## 2026-11-23 run 2: 0 approved, 2 rejected
- 20261123-014924-c96a0a REJECT: Slur in transcript (n-word x2, audio-muted only) plus heavy swearing; not sponsor-safe. Moment (something appears out of nowhere while driving) has no visible setup; generic template hook.
- 20261123-015521-a42e99 REJECT: Slur in transcript (n-word, muted) + 'bitch'; transcript is incoherent fragments with no clear setup->payoff; 3-segment jump-cut edit; generic 'reaction to GTA 6' hook; reaction_score 2.
- SYSTEMIC: slur policy mismatch - engine/edit.py mutes slurs and lets the clip pass (compliance transcript_safe ignores SLUR_RE), but the review bar rejects any clip with a slur; both clips this run wasted a render on it. Engine should hard-skip windows whose transcript matches SLUR_RE. Also highlight start=3.0 fallback window and identical cold_open [9.5,11.2] on both clips (looks hard-coded).

## 2026-11-23 run 3: 0 approved, 2 rejected
- 20261123-035543-a4698d REJECT: Nudity/sexual content: in-game shower scene with a nude character on screen for the whole clip (same scene already rejected as 20261122-055621-9cde81); Dom's commentary ('Scrub, b****') adds nothing - not YouTube/sponsor safe. Filler quote hook.
- 20261123-035716-25a621 REJECT: Crude sexual line captioned ('Suck my f****** nuts'); captions overlap/duplicate ('IT! COME' doubled, 'YOU'RE GONNA' over another line); tow-truck story sequence with no clear setup->payoff; near-duplicate of rejected 20261122-055738-49bb5a (same tow-truck moment and line).
- SYSTEMIC: engine re-renders moments already rejected - both clips this run are the same scenes as 11-22 rejects 9cde81 (nude shower) and 49bb5a (tow truck, 'nuts' line) from the same VOD. Need a rejected-moment memory (VOD url + time window / frame hash) so rejects are never re-queued. Still no nudity/visual safety check; highlight start=3.0 and cold_open [9.5,11.2] fallback again; caption renderer draws overlapping lines.

## 2026-12-01 run: 0 approved, 2 rejected (first own-channel vicecast_own batch)
- 20261201-011837-edc82b REJECT (avg 5.25): AvoidingThePuddle NPC-steals-gun-and-shoots-him moment is good, but blurfill shrinks gameplay to ~25% of frame, cam slot is an unlit green box (no face), Twitch burned-in subs duplicated by our captions, cold open not on the punchline, template hook. Re-cut with full gameplay half, cold open on the gun grab, end ~13.5 s.
- 20261201-011906-52b087 REJECT (avg 3.5): HasanAbi - NPC body in blood pool at ~2.5 s (graphic violence <7 s); confused stat reaction with no payoff; tiny facecam; filler 'first hours' hook.
- SYSTEMIC: own-channel renders still use layout=blurfill (game ~1/4 of frame, facecam a tiny inset) instead of STYLE.md 50/50 split; captions land in the blurred band, not the seam. Engine doesn't detect Twitch-burned-in subtitles (double captions) or empty/green-screen cams. Hooks are generic templates (s_whyyoudont, s_firsthour) rather than specific situation banners.

## 2026-12-01 run 2: 0 approved, 3 rejected (vicecast_own)
- 20261201-080100-ae98c6 REJECT (avg 4.0): lilypichu - ends on ~4 s of pause-map dead air and cuts before her real punchline ("I think I almost pissed myself"); story-mission objective ("Home Sweet Home") on screen; blurfill layout; quote hook.
- 20261201-080132-48194a REJECT (avg 2.75): sashagrey - no moment: 11 s of driving, no event or reaction (reaction_score 1); Twitch burned-in subs duplicated by ours and disagreeing ("Pool boy plumber" vs our text); meaningless quote hook.
- 20261201-080155-70cce9 REJECT (avg 4.25): MissMikkaa - mishap (truck into tree ~2 s) not on frame one; double captions (burned-in Twitch subs); radio-wheel overlay + jump cut; generic "Wait for it..." hook; blurfill.
- SYSTEMIC: 3/3 again rendered layout=blurfill (gameplay ~1/3 of frame, face a small inset) despite the prior run's note; 2/3 have Twitch burned-in subtitles doubled by our captions; quality_floor lets reaction_score=1 clips through; cold_open not placed on the punchline. Opened an issue for blurfill + burned-in subs.

## 2026-12-01 run 3: 0 approved, 1 rejected (vicecast_own)
- 20261201-103850-406a2c REJECT (avg 5.0): Swagg "don't drive slow" -> crash through a gate is a decent moment, but blurfill again (game ~1/3 of frame, faces a thumbnail so the reaction is invisible); frame one is bloody pillar aftermath + gun + red damage tint, not the gate crash; template hook "Chat lost it at this part". Re-cut: cold open on the gate crash, 50/50 split, end ~2 s after the last "no".
- SYSTEMIC: blurfill still the own-channel layout (issue already open); `inspect.duration` reports 20.9 s for a 14.1 s render (source length, not output) - length compliance may be checking the wrong number.

## 2026-12-01 run 4: 0 approved, 2 rejected (vicecast_own)
- 20261201-123915-b8ce96 REJECT (avg 4.25): CohhCarnage vs a small dog - frame one is him kicking the dog + pistol fire at NPCs, captioned threat "kick this dog" (not brand-safe); blurfill, face a tiny inset; Twitch burned-in subs doubled; template "first hours" hook. Re-cut: open on the dog chasing him, ~10 s, end on the last "stop".
- 20261201-123948-9db530 REJECT: Off-game - ohnePixel playing a browser geography quiz with chat on screen, no GTA 6 gameplay (Twitch category != gameplay); filler quote hook "A deep cut".
- SYSTEMIC: Twitch GTA VI category clips include non-GTA content - need a gameplay-presence check on own-channel sources too; blurfill + burned-in subs still unresolved (issue open); quality_floor passed reaction_score 1 again.

## 2026-12-01 run 5: 0 approved, 1 rejected (vicecast_own)
- 20261201-143955-a57c50 REJECT (avg 4.0): Yoon_Froggy - NPC carjacks her car; frame one is decent (NPC climbing in) but captions are garbled ("you're going to kill me, NPC" -> "YOU'RE GOING" / "ME, NPC!", which then freezes ~4 s over other audio), cut ends mid-sentence ("Dude, that..."), back half is the car driving off with no reaction; blurfill, face a thumbnail; template hook "wasn't ready for this".
- SYSTEMIC: caption renderer drops words and holds the last caption over later speech (only 6 caption words for 7 s); blurfill still the own-channel layout (issue open); edit ends at a fixed 7 s window instead of a sentence/reaction boundary.

## 2026-12-01 run 6: 0 approved, 3 rejected (vicecast_own)
- 20261201-174034-ec159e REJECT (avg 4.5): ohnePixel wrecked Bugatti - fixed 7 s cut ends mid-sentence ("That ain't even a car no...") before the punchline ("not paying 6k... a bugari is a bugari"); blurfill, face an inset; template "Wait for it..." hook. Re-cut to ~18 s ending after "a bugari is a bugari".
- 20261201-174051-243ba1 REJECT (avg 1.75): CohhCarnage - story cutscene (Todd dialogue subtitle) with no visible reaction, then ~4.5 s pause-map dead air under a frozen "OFF OH" caption; quote hook; reaction_score 1.
- 20261201-174127-f84b40 REJECT (avg 3.0): BanksAtkin bank "glitch" not visible on screen; frame one = armed robber over downed NPCs; caption "RIGHT THERE'S" frozen ~4.5 s, last 3.5 s uncaptioned; flat reaction, tiny face; template hook.
- SYSTEMIC: 3/3 blurfill again (issue #2). Edit timing: 2/3 renders are exactly 7.0 s (min length) and end mid-sentence; caption renderer freezes a word pair over later speech/dead air (2/3, also a57c50 last run). No cutscene/pause-map detection. quality_floor still passes reaction_score 1. Opened issue for edit window + caption freeze.

## 2026-12-02 run: 0 approved, 1 rejected (vicecast_own)
- 20261202-012801-e49307 REJECT (avg 2.25): Off-game - ohnePixel at his desk reading Twitch chat/a viewer's hospital-baby message, no GTA 6 gameplay; title "in GTA 6" inaccurate; 9.3 s cut ends before any payoff; blurfill; template "Wait for it..." hook.
- SYSTEMIC: second off-game ohnePixel clip from the GTA VI Twitch category (after 9db530) - own-channel source picker still has no gameplay-presence check; vod_title keywords ("unboxing kid baby pregnant") could also pre-filter non-game clips.
