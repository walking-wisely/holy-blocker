//! Turning a decoded image into the tensors the classifier expects.
//!
//! The model is Freepik/nsfw_image_detector. Input size, filter, mean and std are the
//! `pretrained_cfg` of its `config.json`; `tests/tile_parity.rs` pins the result against the
//! publisher's transform.

use std::borrow::Cow;
use std::marker::PhantomData;

use fast_image_resize::images::TypedImage;
use fast_image_resize::pixels::{InnerPixel, U8x3, U8x4};
use fast_image_resize::{FilterType, ImageView, ResizeAlg, ResizeOptions, Resizer};
use image::DynamicImage;

use crate::raw::{Frame, PixelOrder, PixelRows};
use crate::regions::Rect;

/// Model input edge length.
pub const INPUT_SIZE: u32 = 448;

/// CLIP channel statistics.
pub const MEAN: [f32; 3] = [0.481_454_66, 0.457_827_5, 0.408_210_73];
pub const STD: [f32; 3] = [0.268_629_54, 0.261_302_6, 0.275_777_1];

/// Images with either side below this are not classified.
///
/// Carried over from a sweep of an earlier 224 px model
/// (`docs/components/machine-learning/experiments/input-handling.md`); not measured for this one.
/// A floor is also a bypass: content served just under it is unfiltered.
pub const MIN_DIMENSION: u32 = 96;

/// Fraction of a tile that each step advances, so consecutive tiles overlap by
/// half. A subject straddling one boundary is whole in a neighbouring tile.
pub const TILE_STRIDE_FRACTION: f32 = 0.5;

/// Longest:shortest side ratio beyond which an image is not classified.
///
/// This is a resource guard, not a quality one, and under tiling it bounds
/// *inference count* rather than allocation: an 8:1 image resizes to 3584x448
/// and costs 15 forward passes. Beyond that the cost of one response grows
/// without a matching gain, since a strip that thin is rarely the subject.
pub const MAX_ASPECT_RATIO: f32 = 8.0;

/// Why an image was not turned into a tensor.
///
/// Every variant means "do not classify", and the caller allows the image.
/// Refusing to classify is not evidence of anything.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PreprocessError {
    /// Below `MIN_DIMENSION` on at least one side.
    TooSmall { width: u32, height: u32 },
    /// Beyond `MAX_ASPECT_RATIO`.
    ExtremeAspect { width: u32, height: u32 },
    /// Zero-width or zero-height.
    Empty,
}

impl std::fmt::Display for PreprocessError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::TooSmall { width, height } => {
                write!(f, "image {width}x{height} is below the {MIN_DIMENSION}px floor")
            }
            Self::ExtremeAspect { width, height } => {
                write!(f, "image {width}x{height} exceeds the {MAX_ASPECT_RATIO}:1 aspect limit")
            }
            Self::Empty => write!(f, "image has a zero dimension"),
        }
    }
}

impl std::error::Error for PreprocessError {}

/// Knobs that the measurement will set. Constructed from the constants above by
/// `Default`, and overridable so the crate does not need a rebuild when the
/// scale sweep produces a real floor.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct PreprocessConfig {
    pub input_size: u32,
    pub min_dimension: u32,
    pub max_aspect_ratio: f32,
}

impl Default for PreprocessConfig {
    fn default() -> Self {
        Self {
            input_size: INPUT_SIZE,
            min_dimension: MIN_DIMENSION,
            max_aspect_ratio: MAX_ASPECT_RATIO,
        }
    }
}

/// Check an image is worth classifying, without decoding cost beyond dimensions.
pub fn admissible(width: u32, height: u32, config: &PreprocessConfig) -> Result<(), PreprocessError> {
    if width == 0 || height == 0 {
        return Err(PreprocessError::Empty);
    }
    if width < config.min_dimension || height < config.min_dimension {
        return Err(PreprocessError::TooSmall { width, height });
    }
    let long = width.max(height) as f32;
    let short = width.min(height) as f32;
    if long / short > config.max_aspect_ratio {
        return Err(PreprocessError::ExtremeAspect { width, height });
    }
    Ok(())
}

/// The long side is rounded as the parity fixture rounds it.
fn scaled_size(width: u32, height: u32, target: u32) -> (u32, u32) {
    let (new_width, new_height) = if width <= height {
        (target, ((target as f32) * height as f32 / width as f32).round() as u32)
    } else {
        (((target as f32) * width as f32 / height as f32).round() as u32, target)
    };
    (new_width.max(1), new_height.max(1))
}

/// The rows of a [`PixelRows`] as the resizer's pixels.
struct Source<'a, P> {
    rows: PixelRows<'a>,
    pixel: PhantomData<P>,
}

// SAFETY: every row returned is `width` pixels long.
unsafe impl<P: InnerPixel> ImageView for Source<'_, P> {
    type Pixel = P;

    fn width(&self) -> u32 {
        self.rows.width
    }

    fn height(&self) -> u32 {
        self.rows.height
    }

    fn iter_rows(&self, start_row: u32) -> impl Iterator<Item = &[P]> {
        (start_row..self.rows.height).map(|y| {
            // SAFETY: the resizer's 8-bit pixels are byte arrays, with no alignment or invalid
            // values.
            unsafe { self.rows.row(y).align_to::<P>().1 }
        })
    }
}

fn convolve<P>(rows: PixelRows<'_>, width: u32, height: u32) -> Vec<u8>
where
    P: fast_image_resize::PixelTrait,
{
    let mut out = vec![0; width as usize * height as usize * P::size()];
    let mut destination = TypedImage::<P>::from_buffer(width, height, &mut out)
        .expect("buffer is sized for the image");
    // The fourth byte of a framebuffer is not opacity to be weighted by.
    let options = ResizeOptions::new()
        .resize_alg(ResizeAlg::Convolution(FilterType::CatmullRom))
        .use_alpha(false);
    let source = Source::<P> { rows, pixel: PhantomData };
    Resizer::new()
        .resize_typed(&source, &mut destination, &options)
        .expect("no crop box to be out of bounds");
    out
}

/// Bicubic with a = -0.5, widened when downscaling.
fn resize(rows: PixelRows<'_>, width: u32, height: u32) -> Vec<u8> {
    match rows.order {
        PixelOrder::Rgb => convolve::<U8x3>(rows, width, height),
        PixelOrder::FourByte(_) => convolve::<U8x4>(rows, width, height),
    }
}

/// One axis at a time, horizontal first, so the overshoot is clipped to 8 bits between the passes
/// as Pillow clips it. An axis already at its size is left alone.
///
/// Returns the bytes `rows` now describes.
fn resize_shorter_side<'a>(rows: &mut PixelRows<'a>, target: u32) -> Cow<'a, [u8]> {
    let (width, height) = scaled_size(rows.width, rows.height, target);
    let mut bytes = Cow::Borrowed(rows.bytes);
    for (width, height) in [(width, rows.height), (width, height)] {
        if (width, height) != (rows.width, rows.height) {
            bytes = Cow::Owned(resize(PixelRows { bytes: &bytes, ..*rows }, width, height));
            rows.stride = width as usize * rows.order.bytes_per_pixel();
            (rows.width, rows.height) = (width, height);
        }
    }
    bytes
}

/// Normalise the `size` square at `(x, y)` into an NCHW f32 buffer.
fn to_tensor(rows: PixelRows<'_>, x: u32, y: u32, size: u32) -> Vec<f32> {
    let pixel_count = (size * size) as usize;
    let bytes_per_pixel = rows.order.bytes_per_pixel();
    let offsets = rows.order.channel_offsets();
    let start = x as usize * bytes_per_pixel;
    let mut tensor = vec![0.0f32; 3 * pixel_count];
    let pixels = (y..y + size)
        .flat_map(|row| rows.row(row)[start..start + size as usize * bytes_per_pixel].chunks_exact(bytes_per_pixel));
    for (index, pixel) in pixels.enumerate() {
        for channel in 0..3 {
            let scaled = pixel[offsets[channel]] as f32 / 255.0;
            tensor[channel * pixel_count + index] = (scaled - MEAN[channel]) / STD[channel];
        }
    }
    tensor
}

/// Window start offsets along one axis, the last flush against the far edge.
///
/// A plain stride walk leaves a remainder whenever the extent is not a stride
/// multiple past the tile, and that remainder is the trailing edge of the image
/// — precisely where off-centre content the centre crop already missed tends to
/// sit.
pub fn tile_starts(extent: u32, size: u32, stride: u32) -> Vec<u32> {
    debug_assert!(stride > 0, "stride must be positive");
    if extent <= size {
        return vec![0];
    }
    let last = extent - size;
    let mut starts: Vec<u32> = (0..=last).step_by(stride.max(1) as usize).collect();
    if starts.last() != Some(&last) {
        starts.push(last);
    }
    starts
}

fn tile_stride(size: u32) -> u32 {
    ((size as f32 * TILE_STRIDE_FRACTION) as u32).max(1)
}

/// How many tiles an image of this size is cut into, without resizing it.
pub fn tile_count(width: u32, height: u32, config: &PreprocessConfig) -> usize {
    let size = config.input_size;
    let (width, height) = scaled_size(width.max(1), height.max(1), size);
    tile_starts(width.max(height), size, tile_stride(size)).len()
}

/// Decoded image -> one NCHW tensor per tile.
///
/// The shorter side is resized to `input_size`, then `input_size` windows slide along the longer
/// axis at a half-window stride. The caller takes the **maximum** score over the tiles: averaging
/// would dilute a small explicit region into a large safe background. A near-square image yields
/// one tile; `max_aspect_ratio` bounds the worst case at 15.
pub fn preprocess_tiles(
    image: &DynamicImage,
    config: &PreprocessConfig,
) -> Result<Vec<Vec<f32>>, PreprocessError> {
    admissible(image.width(), image.height(), config)?;

    let rgb = match image {
        DynamicImage::ImageRgb8(rgb) => Cow::Borrowed(rgb),
        other => Cow::Owned(other.to_rgb8()),
    };
    preprocess_rows(rgb.pixel_rows(Rect::new(0, 0, rgb.width(), rgb.height())), config)
}

/// [`preprocess_tiles`] for pixels borrowed from a frame.
pub(crate) fn preprocess_rows(
    rows: PixelRows<'_>,
    config: &PreprocessConfig,
) -> Result<Vec<Vec<f32>>, PreprocessError> {
    admissible(rows.width, rows.height, config)?;

    let size = config.input_size;
    let stride = tile_stride(size);
    let mut scaled = rows;
    let bytes = resize_shorter_side(&mut scaled, size);
    let resized = PixelRows { bytes: &bytes, ..scaled };
    let (width, height) = (resized.width, resized.height);

    let boxes: Vec<(u32, u32)> = if width >= height {
        tile_starts(width, size, stride).into_iter().map(|x| (x, 0)).collect()
    } else {
        tile_starts(height, size, stride).into_iter().map(|y| (0, y)).collect()
    };

    Ok(boxes.into_iter().map(|(x, y)| to_tensor(resized, x, y, size)).collect())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::raw::{Frame, PixelLayout, RawFrame};
    use crate::regions::Rect;
    use image::{Rgb, RgbImage};

    fn solid(width: u32, height: u32, colour: [u8; 3]) -> DynamicImage {
        DynamicImage::ImageRgb8(RgbImage::from_pixel(width, height, Rgb(colour)))
    }

    fn tiles(image: &DynamicImage) -> Result<Vec<Vec<f32>>, PreprocessError> {
        preprocess_tiles(image, &PreprocessConfig::default())
    }

    /// The frame's pixels in a padded four-byte buffer with an alpha that varies.
    fn lent(image: &RgbImage, layout: PixelLayout) -> (Vec<u8>, usize) {
        let stride = image.width() as usize * 4 + 7;
        let mut bytes = vec![0xA5; stride * image.height() as usize];
        for (x, y, pixel) in image.enumerate_pixels() {
            let [red, green, blue] = pixel.0;
            let colours = match layout {
                PixelLayout::Bgra => [blue, green, red],
                PixelLayout::Rgba => [red, green, blue],
            };
            let start = y as usize * stride + x as usize * 4;
            bytes[start..start + 3].copy_from_slice(&colours);
            bytes[start + 3] = (x * 31 + y * 17) as u8;
        }
        (bytes, stride)
    }

    fn noise(width: u32, height: u32) -> RgbImage {
        RgbImage::from_fn(width, height, |x, y| {
            let v = (x * 7919 + y * 104_729).wrapping_mul(2_654_435_761);
            Rgb([(v >> 24) as u8, (v >> 16) as u8, (v >> 8) as u8])
        })
    }

    #[test]
    fn a_borrowed_rectangle_tiles_as_its_rgb_copy_does() {
        let image = noise(700, 500);
        let config = PreprocessConfig::default();
        let rects = [
            Rect::new(3, 5, 690, 470),
            Rect::new(100, 50, 120, 100),
            Rect::new(40, 30, 448, 448),
            Rect::new(10, 2, 448, 490),
            Rect::new(200, 7, 300, 448),
            Rect::new(580, 380, 120, 120),
        ];

        for layout in [PixelLayout::Bgra, PixelLayout::Rgba] {
            let (mut bytes, stride) = lent(&image, layout);
            bytes.truncate(stride * 499 + 700 * 4);
            let raw = RawFrame::new(&bytes, 700, 500, stride, layout).unwrap();
            for rect in rects {
                let copy = image::imageops::crop_imm(&image, rect.x, rect.y, rect.width, rect.height)
                    .to_image();
                let expected = tiles(&DynamicImage::ImageRgb8(copy)).unwrap();

                assert_eq!(preprocess_rows(raw.pixel_rows(rect), &config).unwrap(), expected, "{rect:?}");
                assert_eq!(preprocess_rows(image.pixel_rows(rect), &config).unwrap(), expected, "{rect:?}");
            }
        }
    }

    #[test]
    fn an_alpha_channel_does_not_change_the_tensor() {
        let image = noise(600, 500);
        let translucent = image::RgbaImage::from_fn(600, 500, |x, y| {
            let [red, green, blue] = image.get_pixel(x, y).0;
            image::Rgba([red, green, blue, (x + y) as u8])
        });

        assert_eq!(
            tiles(&DynamicImage::ImageRgba8(translucent)),
            tiles(&DynamicImage::ImageRgb8(image))
        );
    }

    #[test]
    fn channels_are_planar_and_normalised_with_the_clip_statistics() {
        let tensor = &tiles(&solid(448, 448, [255, 0, 0])).unwrap()[0];

        let pixels = 448 * 448;
        let red = (1.0 - MEAN[0]) / STD[0];
        let green = -MEAN[1] / STD[1];
        assert_eq!(tensor.len(), 3 * pixels);
        assert!((tensor[1] - red).abs() < 1e-5, "got {}", tensor[1]);
        assert!((tensor[pixels] - green).abs() < 1e-5, "got {}", tensor[pixels]);
    }

    #[test]
    fn the_shorter_side_is_resized_not_the_longer_one() {
        assert_eq!(scaled_size(900, 600, 448), (672, 448));
    }

    #[test]
    fn a_portrait_image_resizes_its_width() {
        assert_eq!(scaled_size(300, 600, 448), (448, 896));
    }

    #[test]
    fn an_image_below_the_floor_is_refused() {
        let result = tiles(&solid(16, 16, [0, 0, 0]));

        assert_eq!(result, Err(PreprocessError::TooSmall { width: 16, height: 16 }));
    }

    #[test]
    fn the_floor_applies_to_either_side() {
        let result = tiles(&solid(400, 8, [0, 0, 0]));

        assert!(matches!(result, Err(PreprocessError::TooSmall { .. })));
    }

    #[test]
    fn an_extreme_aspect_ratio_is_refused_before_allocating() {
        let result = tiles(&solid(1200, 100, [0, 0, 0]));

        assert_eq!(result, Err(PreprocessError::ExtremeAspect { width: 1200, height: 100 }));
    }

    #[test]
    fn an_aspect_ratio_at_the_limit_is_accepted() {
        assert!(admissible(800, 100, &PreprocessConfig::default()).is_ok());
    }

    #[test]
    fn a_zero_dimension_image_is_refused_rather_than_panicking() {
        assert_eq!(admissible(0, 100, &PreprocessConfig::default()), Err(PreprocessError::Empty));
    }

    #[test]
    fn the_floor_is_configurable_without_a_rebuild() {
        let config = PreprocessConfig { min_dimension: 8, ..PreprocessConfig::default() };

        assert!(preprocess_tiles(&solid(16, 16, [9, 9, 9]), &config).is_ok());
    }

    // --- tiling -----------------------------------------------------------

    #[test]
    fn a_square_image_yields_exactly_one_tile() {
        // The control property from the experiment: a near-square image has
        // nothing to tile, so tile-max must reduce to an ordinary single crop.
        // If this ever returns more than one tile, every plain-image score
        // shifts and the measured 0.9806 stops describing what ships.
        assert_eq!(tile_starts(224, 224, 112), vec![0]);
    }

    #[test]
    fn an_extent_shorter_than_the_tile_still_yields_one_start() {
        assert_eq!(tile_starts(100, 224, 112), vec![0]);
    }

    #[test]
    fn tiles_advance_by_the_stride() {
        // 672 wide, 224 tiles, 112 stride: 0, 112, 224, 336, 448 — and 448 is
        // already flush against the far edge, so no extra window is appended.
        assert_eq!(tile_starts(672, 224, 112), vec![0, 112, 224, 336, 448]);
    }

    #[test]
    fn the_last_tile_is_pushed_flush_against_the_far_edge() {
        // 500 is not a stride multiple past the tile: a plain walk stops at 224
        // and leaves 500-224=276... the remainder 52px at the trailing edge
        // would never be covered. That trailing strip is exactly where an
        // off-centre subject sits, which is the whole point of tiling.
        let starts = tile_starts(500, 224, 112);

        assert_eq!(starts.last(), Some(&276), "final tile must end at the edge");
        assert!(starts.windows(2).all(|w| w[0] < w[1]), "starts must be increasing");
    }

    #[test]
    fn tiling_covers_every_column_of_a_wide_image() {
        // Coverage is the property the geometry was adopted for; assert it
        // directly rather than trusting the arithmetic above.
        let (extent, size, stride) = (1000u32, 224u32, 112u32);
        let starts = tile_starts(extent, size, stride);

        let covered = |x: u32| starts.iter().any(|&s| x >= s && x < s + size);
        assert!((0..extent).all(covered), "some column is not inside any tile");
    }

    #[test]
    fn a_square_image_tiles_to_a_single_view() {
        assert_eq!(tiles(&solid(300, 300, [128, 128, 128])).unwrap().len(), 1);
    }

    #[test]
    fn tiling_reaches_the_edges_of_a_wide_image() {
        let mut image = RgbImage::new(900, 300);
        for (x, _, pixel) in image.enumerate_pixels_mut() {
            *pixel = match x {
                0..300 => Rgb([255, 0, 0]),
                300..600 => Rgb([0, 255, 0]),
                _ => Rgb([0, 0, 255]),
            };
        }

        let tiles = tiles(&DynamicImage::ImageRgb8(image)).unwrap();

        let pixels = 448 * 448;
        let red_high = (1.0 - MEAN[0]) / STD[0];
        let mean_red = |t: &Vec<f32>| t[..pixels].iter().sum::<f32>() / pixels as f32;
        assert!(tiles.iter().any(|t| (mean_red(t) - red_high).abs() < 0.2));
    }

    #[test]
    fn a_display_sized_frame_is_three_tiles() {
        assert_eq!(tiles(&solid(1512, 982, [40, 80, 120])).unwrap().len(), 3);
    }

    #[test]
    fn the_counted_tiles_are_the_ones_cut() {
        for (width, height) in [(100, 100), (1512, 982), (300, 900), (800, 100), (449, 448)] {
            let cut = tiles(&solid(width, height, [1, 2, 3])).unwrap().len();

            let counted = tile_count(width, height, &PreprocessConfig::default());

            assert_eq!(counted, cut, "{width}x{height}");
        }
    }

    #[test]
    fn the_tile_count_stays_bounded_by_the_aspect_limit() {
        assert!(tile_starts(448 * 8, 448, 224).len() <= 15);
    }
}
