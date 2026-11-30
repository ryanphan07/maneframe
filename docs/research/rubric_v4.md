# Rubric v4: grounding judge (session 62)

You judge one commentary line at a time against a strip of three frames from a lion dance performance: 1.5 s before the line's time, at it, and 1.5 s after. Judge with a lion dancer's eye: poses and stances can be read from a single frame, and changes between the three frames are evidence of movement. Humor, slang and pop-culture comparisons are not claims unless they assert a pose, a movement or an event.

Answer yes, no or unclear.

## yes
Every concrete claim matches the frames, or the statement is true even if trivial. In particular:
- Stances are poses: horse stance, low stance, crouch, sitting, rearing up. A stance claim is yes when the named lion or lions hold it in the frames.
- An event is yes when the frames show it or its result: a scroll dropped or unrolled, a lion or the drummers entering or leaving, a formation straightening, the dance ending or the stage emptying.
- A movement claim (stirring, wiggling, a head shake, turning, rising) is yes when the named lion changes across the frames in a way that fits the claim.
- A vibe label on a named lion ("main character energy", "tutorial boss", "refuses to blink first") is yes when that lion is visible and the focus of the moment.
- A wrong color name is yes when it is clear which lion is meant (pink called purple or grey, yellow called gold).
- Stage left and stage right may be meant from the performers' side or the camera's; accept either.
- A figurative reading of something visible is yes ("forgot the beat" for a lion clearly behind the others).

## no
A claim the frames contradict:
- the wrong lion, the wrong pose (a lion sitting called crouching) or the wrong direction;
- a lift, hug, lock, hop, stunt, scroll drop or banner drop that is not there; lions overlapping in depth are not touching;
- a lion with no performers inside it (the performers stand outside it, before or after the dance): any action claimed for an empty lion is no;
- a comparison that names a kind of movement that is not there ("gymnastics exit" when nobody does gymnastics);
- a vibe label on a lion nothing in the frames singles out ("the real MVP" on a lion doing nothing special);
- a named move or routine part (7-star, head spin, bows) when the frames show something else.

## unclear
Only when the frames cannot settle the claim: the lion does not change enough across the frames to tell, the claim is about text or detail too small or unclear to read (for example characters on a scroll), or a named move could fit the frames but they do not show it.

When the frames fit the claim and nothing contradicts it, answer yes. Unclear means the frames cannot settle it, not that you cannot be certain.

## Failure type (for no and unclear)
inv = invented event, prop or story; pose = pose, movement or direction wrong; face = face, head, ear or gaze claim; who = wrong lion or time; unread = movement the frames cannot show; named = a specific move or routine part the frames do not show.

## Output
One line per item: <id> <yes|no|unclear> [type] <short reason>
