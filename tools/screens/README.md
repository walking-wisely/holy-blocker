# holy-screens

Labelled synthetic screenshots for testing a picture-rectangle finder: does it box the pictures on a
screen and leave text, interface chrome and flat backgrounds alone. Content plays no part; the
photos are benign. The finder itself is not here: it is `packages/image-sandbox`, whose boxes come from
`cargo run --release --example screen_boxes -- <screens dir> predictions.json`, run in that package.

## Commands

From this directory:

```sh
uv sync
uv run playwright install chromium
uv run pytest
uv run holy-screens generate --seed 1            # 480 screens, about 430 MB
uv run holy-screens overlay ~/.holy-blocker/screens/seed-1 [id ...]
uv run holy-screens evaluate ~/.holy-blocker/screens/seed-1 predictions.json
```

`generate` downloads the photos on first use into `~/.cache/holy-screens/photos` and writes to
`~/.holy-blocker/screens/seed-N` unless `--out` says otherwise. It refuses a directory inside a
repository. Nothing it writes is committed; delete a set when it is no longer needed.

## Output

Per screen, `<id>.png` and `<id>.json`, plus `manifest.json`. All boxes are `[x, y, width, height]`
in image pixels.

| Field                | Meaning                                                                                                                                   |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `pictures[].box`     | bounding box of the visible part                                                                                                          |
| `pictures[].visible` | the visible part as disjoint rectangles                                                                                                   |
| `pictures[].ignore`  | a sliver: finding it is neither required nor counted as false                                                                             |
| `pictures[].tags`    | `avatar`, `background`, `circle`, `clipped`, `dark`, `low_contrast`, `occluded`, `rounded`, `text_over`, `thumbnail`, `touching`, `video` |
| `text`, `chrome`     | visible regions that are not pictures                                                                                                     |
| `tags`               | the picture tags present, or `no_pictures`                                                                                                |

Layouts: chat, feed, gallery, article, editor, terminal, document, settings, desktop, video,
landing (picture as page background) and flat (boxes shaped like pictures, never a picture). Themes,
fonts, densities, viewport sizes and scale factors 1 and 2 vary.

## Predictions and report

`predictions.json` is `{"<screen id>": [[x, y, width, height], ...]}` with an entry, possibly empty,
for every screen.

| Figure                   | Definition                                                                                                                          |
| ------------------------ | ----------------------------------------------------------------------------------------------------------------------------------- |
| `recall.covered`         | share of pictures with at least 90% of the visible part inside the predictions                                                      |
| `recall.found`           | share of pictures matched by one box at IoU 0.5 or more                                                                             |
| `recall.resolved`        | share at least 90% inside one box whose short side is at most `--input-size`/96 of theirs; a picture longer than that takes several |
| `resolved_by_floor`      | the same figures for pictures with a short side of 96 px or more on screen, and below                                               |
| `recall_by_size`         | by short side: `tiny` under 64 px, `small` under 160, `medium` under 384, `large`                                                   |
| `screen_recall`          | mean and worst screen, by `covered`                                                                                                 |
| `false_boxes`            | boxes less than half on pictures and matching none, split by what they are mostly on                                                |
| `area.sent_over_picture` | predicted area divided by visible picture area                                                                                      |

Predicting the truth boxes exactly gives a `sent_over_picture` above 1, because the box of a partly
hidden picture also holds what hides it. One box over the whole screen scores full `covered` recall, so read it beside `found`, `resolved` and the area.

## Checks and limits

Each screen is painted a second time with every picture magenta and overlays hidden, and
`generate` fails if a magenta pixel falls outside the boxes or a box is not filled.

The same seed gives byte-identical files on one machine and one locked environment. Fonts come from
the operating system, so another machine renders other pixels.

These are generated pages in one browser engine. They have no native application chrome, video
codec artefacts, animation or colour management, and a recall measured here is not a recall on real
screens.

## Photos

`src/holy_screens/photos.json` lists COCO `val2017` images by id and SHA-256. The annotations are
CC BY 4.0; the images are Flickr uploads that the COCO Consortium does not own
([terms](https://cocodataset.org/#termsofuse)). The list keeps only CC BY, CC BY-SA, no known
copyright restrictions and US government works, and they are not redistributed here.

Images with a person box, person keypoints or a caption mentioning a person are excluded. COCO does
not annotate every person, so the selection was also looked through by eye and `rejected.json`
holds what that removed. Anyone changing the list looks through the new images too.

To rebuild it, download `annotations_trainval2017.zip` from the COCO site into an empty directory
(SHA-256 `113a836d90195ee1f884e704da6304dfaaecff1f023f49b6ca93c4aaae470268`) and run:

```sh
uv run holy-screens build-list path/to/annotations_trainval2017.zip
```
