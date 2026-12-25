# ADR: Running the screen image classifier less often

| Field             | Value      |
| ----------------- | ---------- |
| **Status**        | Accepted   |
| **Date**          | 2026-12-25 |
| **Owner**         | Ivan Dutov |
| **Supersedes**    | —          |
| **Superseded by** | —          |

---

## Context

The macOS daemon classifies the last captured frame every 500 ms (`ScanLoopConfig.imageInterval`).
ScreenCaptureKit sends no new frame while the display is unchanged (`SCStream.h`,
`SCFrameStatusIdle`), and the daemon keeps the last one, so a still screen is classified again and
again. Each scan is several tiles, each one model pass. The power this costs decides whether a
person leaves image scanning on.

## Decision

All of the following are built and shipped together, in `packages/image-sandbox`, so the logic is
testable without a screen and usable by another desktop platform.

1. **Unchanged regions are not classified again.** A region keeps its last score while its source
   pixels are identical.
2. **Flat regions are not classified.**
3. **Only picture-like rectangles are classified**, found with classic computer vision, so walls of
   text and interface chrome are not scored. A trained detector is considered only if this misses
   too much.

The owner chose to ship the skips that can miss content (2 and 3) together with the one that cannot
(1), and to measure the miss rate afterwards. The reviews below advised holding 2 and 3 until
measured.

Image classification stays outside the MVP ([mvp-scope.md](mvp-scope.md)). This is work the owner
chose to do now, and no release claims it until a block has been observed.

## Rules every skip follows

- Identical means a comparison over every pixel of the region. The daemon's `FrameFingerprint`
  samples every 97th byte and is not used for this.
- Only a successful score is remembered. A region that could not be classified is not stored as
  allowed.
- Remembered scores live in memory, are never logged or sent, and are dropped when the model,
  thresholds, display or frame geometry change.
- A whole-frame pass runs at intervals regardless of the gates (default 30 s, tunable), so a missed
  picture is not missed for as long as it stays on screen.
- If region finding fails, the whole frame is classified.
- "Flat" is judged block by block. A single variance figure for a whole region would hide a small
  picture on a plain background.
- A small region is enlarged and classified, not dropped for being under the size floor.
  Where small regions crowd one cell of the model input's size, the cell is scored once instead, so
  that a busy screen cannot demand unbounded passes. Such a cell is not enlarged; this is an
  implementation choice that awaits the owner's confirmation.
- No skip depends on which application is in front or on a fixed screen position.
- Logs record how many regions were scored and skipped, never their content. A skipped region is not
  recorded as a score of zero.

## Operating point

Classifying found rectangles instead of the fixed tiles changes the geometry, so a threshold
measured for the tiles does not carry over
([classifier-operating-point.md](classifier-operating-point.md)).

## Measuring misses

No explicit imagery is held ([image-corpus-custody.md](image-corpus-custody.md)). What can be
measured is how often a picture placed on a synthetic screen reaches the classifier: small pictures,
dark or faded ones, pictures behind or inside text, borderless and irregular ones, video frames. The
worst case is reported beside the mean. This assumes the gates treat explicit pictures like benign
ones, which cannot be checked.

The screens come from [`tools/screens`](../../tools/screens/README.md): generated pages with benign,
person-free photos and ground truth taken from the DOM. A seed reproduces a set, which is written
outside the repository so that boxes can be checked by eye, and deleted when done.

Generated screens cannot show how often the finder boxes something on a real screen that is not a
picture. For that the owner has decided to allow a debug-only mode that saves real captures on
their own machine:

- off unless switched on by hand, and absent from release builds;
- stored outside the repository, readable by the owner alone, and excluded from backups;
- never committed, logged or sent anywhere;
- deleted after review.

## Rejected

- **Ultralytics YOLO.** Its vendor applies AGPL-3.0 to the code and to models trained with it, which
  conflicts with this repository's licence. If a detector is needed, use permissively licensed code,
  and decide on its training data first: training on a corpus is a use the custody decision does not
  yet cover.
- **A perceptual or thumbnail difference** to decide "unchanged": a small new picture can pass it.
- **Skipping by application or screen area:** both are easy to imitate.

## What this does not cover

Reviewed for bypass, mission intent, and legal and privacy before being recorded. These remain:

- A picture the rectangle finder does not see (circular or feathered edges, collages, full-bleed
  backgrounds, edges matching the page) is not scored until the periodic whole-frame pass, which
  sees it only at the whole-frame resolution.
- Faded, very dark or low-contrast imagery can be treated as flat.
- Animation and video change every frame and gain little from any of this.
- Only the first display is captured, which is unchanged by this decision.
