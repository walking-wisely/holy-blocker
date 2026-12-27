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
uv run holy-screens generate --seed 5 --art drawn   # or cel: flat-colour art in place of photos
```

`generate` downloads the photos on first use into `~/.cache/holy-screens/photos` and writes to
`~/.holy-blocker/screens/seed-N` unless `--out` says otherwise. It refuses a directory inside a
repository. Nothing it writes is committed; delete a set when it is no longer needed.

`--art drawn` and `--art cel` paint original procedural pictures into the same layouts a seed gives
with photos, so the three sets differ only in the pictures.

## Public datasets

`holy-screens datasets` measures the finder on labelled screenshots from
[Screen2AX-Element](https://huggingface.co/datasets/macpaw-research/Screen2AX-Element) (macOS,
Apache-2.0), [webui-7k-elements](https://huggingface.co/datasets/biglab/webui-7k-elements) (web,
[WebUI terms](https://github.com/js0nwu/webui/blob/main/COPYRIGHT.txt)) and
[Rico](http://www.interactionmining.org/rico.html) screenshots with
[CLAY](https://github.com/google-research-datasets/clay) labels (Android). Accept the WebUI and
Rico research terms before downloading.

```sh
uv run holy-screens datasets download     # about 8 GB, pinned by revision and SHA-256
uv run holy-screens datasets prepare      # screenshots and truth files
for art in photo drawn cel; do
  uv run holy-screens generate --seed 5 --art $art --out ~/.cache/holy-screens/datasets/synthetic-$art
done
uv run holy-screens datasets run          # builds the finder, prints aggregate tables
uv run holy-screens datasets audit-sample # overlays and an empty answers.csv per dataset
uv run holy-screens datasets audit-score  # rates corrected by the filled answers.csv
```

`audit-sample` refuses to replace a filled `answers.csv` unless given `--overwrite-answers`.

`run` saves every 500 screens, so it can be interrupted and started again to continue. With
`--minutes N` it starts no new shard after N minutes and reports on the screens done, which are
spread evenly over each set; `--minutes 0` only reports.
Saved figures are dropped when the finder or the scoring of a screen changes; after `prepare`, delete
`~/.cache/holy-screens/runs` yourself.

The sets are not filtered for adult imagery. By default the downloads, screenshots and truth files
(`datasets/`), the run records (`runs/latest/`) and the audit crops (`audit/`) are under
`~/.cache/holy-screens`, in directories these commands make owner-only and exclude from Time Machine.
The photos and generated art beside them are neither. No screenshot, truth file or per-screen listing
is committed. Nothing expires: delete those three directories when the measurement is done.

| Dataset   | Picture                 | Ignored                                                                | Grouped by | Cannot measure                                                                  |
| --------- | ----------------------- | ---------------------------------------------------------------------- | ---------- | ------------------------------------------------------------------------------- |
| screen2ax | `AXImage`, icons too    | nothing                                                                | app        | video, backgrounds and pictures the app does not expose to accessibility        |
| webui     | `img`, `figure`         | canvas, frames, plugins, application and symbol roles                  | page       | CSS background images, video; the repack has no address, so no split by site    |
| rico      | CLAY `IMAGE`            | icons, maps, ads, video, background images, web views                  | app        | pictures inside web views, video frames without a label                         |

A `figure` around an `img` counts once. Unlabelled pictures make the false-box figures upper
bounds; the audit sample is what corrects them.

A rate is a ratio of counts inside one dataset, and across datasets only the unweighted mean and
the worst are given. Intervals resample whole apps or pages. Half of the groups are held out by a
hash of their name; constants are chosen on the other half, and the audit sample is drawn from it.

A picture is missed when the crops of the first six passes, the whole-frame pass among them, hold
under 90% of it, or hold it only shrunk below 96 px at the 448 px model input. The pass order is
the gate's own, recorded by `screen_boxes`. False boxes are counted twice: for the crops the
finder gives the model, without the gate's whole-frame pass, and for the finder's boxes before
they are squared and shared.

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
