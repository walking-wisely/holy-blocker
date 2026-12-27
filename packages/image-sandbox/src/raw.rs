//! Raw framebuffer input, for callers that never had an encoded image.
//!
//! [`crate::sandbox::ImageSandbox::check`] takes encoded bytes because its first
//! caller is `mitm-proxy`, which is holding an HTTP response body. The screen
//! path has no encoded form: `ScreenCaptureKit` hands the macOS daemon a BGRA
//! framebuffer whose rows may be padded. [`RawFrame`] reads it where it lies,
//! and the regions that are scored are resized from it directly.
//!
//! Alpha is never read: the classifier's input tensor is RGB, and a scaled
//! screen capture does not keep alpha opaque.

use image::RgbImage;

use crate::regions::Rect;

/// The colours of a frame, however its bytes are laid out.
pub trait Frame {
    fn dimensions(&self) -> (u32, u32);

    /// Red, green and blue of one pixel inside the frame.
    fn rgb(&self, x: u32, y: u32) -> [u8; 3];

    /// [`Frame::rgb`] as `0x00RRGGBB`.
    fn packed(&self, x: u32, y: u32) -> u32 {
        let [red, green, blue] = self.rgb(x, y);
        u32::from_be_bytes([0, red, green, blue])
    }

    /// Three bytes a pixel for `width` pixels of row `y` from `x`. `scratch` holds them when the
    /// frame does not store them that way.
    fn rgb_row<'a>(&'a self, x: u32, y: u32, width: u32, scratch: &'a mut Vec<u8>) -> &'a [u8];

    /// The pixels of a rectangle inside the frame, not copied.
    fn pixel_rows(&self, rect: Rect) -> PixelRows<'_>;

    fn crop(&self, rect: Rect) -> RgbImage {
        let rows = self.pixel_rows(rect);
        let mut rgb = Vec::with_capacity(rect.width as usize * rect.height as usize * 3);
        for y in 0..rect.height {
            for pixel in rows.row(y).chunks_exact(rows.order.bytes_per_pixel()) {
                rgb.extend(rows.order.channel_offsets().map(|offset| pixel[offset]));
            }
        }
        RgbImage::from_raw(rect.width, rect.height, rgb)
            .expect("rgb buffer is width * height * 3 by construction")
    }
}

fn assert_inside(rect: Rect, width: u32, height: u32) {
    let fits = |start: u32, length, limit| start.checked_add(length).is_some_and(|end| end <= limit);
    assert!(
        fits(rect.x, rect.width, width) && fits(rect.y, rect.height, height),
        "rect outside the frame"
    );
}

/// How a pixel's colours are stored.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PixelOrder {
    Rgb,
    FourByte(PixelLayout),
}

impl PixelOrder {
    pub(crate) fn bytes_per_pixel(self) -> usize {
        match self {
            Self::Rgb => 3,
            Self::FourByte(_) => BYTES_PER_PIXEL,
        }
    }

    pub(crate) fn channel_offsets(self) -> [usize; 3] {
        match self {
            Self::Rgb => [0, 1, 2],
            Self::FourByte(layout) => layout.channel_offsets(),
        }
    }
}

/// A rectangle of pixels whose rows start `stride` bytes apart.
#[derive(Debug, Clone, Copy)]
pub struct PixelRows<'a> {
    pub(crate) bytes: &'a [u8],
    pub(crate) stride: usize,
    pub(crate) width: u32,
    pub(crate) height: u32,
    pub(crate) order: PixelOrder,
}

impl<'a> PixelRows<'a> {
    pub(crate) fn row(&self, y: u32) -> &'a [u8] {
        let start = y as usize * self.stride;
        &self.bytes[start..start + self.width as usize * self.order.bytes_per_pixel()]
    }
}

impl Frame for RgbImage {
    fn dimensions(&self) -> (u32, u32) {
        RgbImage::dimensions(self)
    }

    fn rgb(&self, x: u32, y: u32) -> [u8; 3] {
        self.get_pixel(x, y).0
    }

    fn rgb_row<'a>(&'a self, x: u32, y: u32, width: u32, _: &'a mut Vec<u8>) -> &'a [u8] {
        let start = (y as usize * self.width() as usize + x as usize) * 3;
        &self.as_raw()[start..start + width as usize * 3]
    }

    fn pixel_rows(&self, rect: Rect) -> PixelRows<'_> {
        assert_inside(rect, self.width(), self.height());
        let stride = self.width() as usize * 3;
        let start = rect.y as usize * stride + rect.x as usize * 3;
        PixelRows {
            bytes: &self.as_raw()[start.min(self.as_raw().len())..],
            stride,
            width: rect.width,
            height: rect.height,
            order: PixelOrder::Rgb,
        }
    }
}

/// Channel order of a 4-bytes-per-pixel framebuffer.
///
/// `Bgra` is what `ScreenCaptureKit` delivers under
/// `kCVPixelFormatType_32BGRA`, which the macOS daemon sets explicitly — the
/// macOS 26.5 default is biplanar `420v`, whose stride is the Y plane's and
/// cannot be read as packed pixels at all. See
/// `docs/components/mac-daemon/plan.md`, the first live e2e pass.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PixelLayout {
    Bgra,
    Rgba,
}

impl PixelLayout {
    /// Byte offsets of red, green and blue within one pixel.
    fn channel_offsets(self) -> [usize; 3] {
        match self {
            PixelLayout::Bgra => [2, 1, 0],
            PixelLayout::Rgba => [0, 1, 2],
        }
    }
}

/// Why a raw buffer could not be read as an image.
///
/// Every variant means the caller's geometry is unusable or disagrees with its
/// buffer, which is a fault in us rather than evidence about the content — so
/// every caller treats these as allow, per the sandbox's fail-open rule.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RawFrameError {
    /// Zero width or height. The macOS daemon's `CapturedFrame.empty` is
    /// exactly this, and it is the ordinary state before the first frame
    /// arrives rather than a malfunction.
    Empty,
    StrideTooNarrow { minimum: usize, actual: usize },
    BufferTooSmall { expected: usize, actual: usize },
}

impl std::fmt::Display for RawFrameError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            RawFrameError::Empty => write!(f, "raw frame has zero width or height"),
            RawFrameError::StrideTooNarrow { minimum, actual } => write!(
                f,
                "raw frame rows are {actual} bytes apart, need at least {minimum}"
            ),
            RawFrameError::BufferTooSmall { expected, actual } => write!(
                f,
                "raw frame buffer is {actual} bytes, need at least {expected}"
            ),
        }
    }
}

impl std::error::Error for RawFrameError {}

/// A 4-channel framebuffer: one byte each for blue, green, red and alpha (or
/// the RGBA permutation of the same).
pub const BYTES_PER_PIXEL: usize = 4;

/// A borrowed 4-channel framebuffer whose rows start `stride` bytes apart.
#[derive(Debug, Clone, Copy)]
pub struct RawFrame<'a> {
    pixels: &'a [u8],
    width: u32,
    height: u32,
    stride: usize,
    layout: PixelLayout,
}

impl<'a> RawFrame<'a> {
    /// The last row need not be padded, and bytes past it are ignored.
    pub fn new(
        pixels: &'a [u8],
        width: u32,
        height: u32,
        stride: usize,
        layout: PixelLayout,
    ) -> Result<Self, RawFrameError> {
        if width == 0 || height == 0 {
            return Err(RawFrameError::Empty);
        }
        let row = (width as usize).saturating_mul(BYTES_PER_PIXEL);
        if stride < row {
            return Err(RawFrameError::StrideTooNarrow {
                minimum: row,
                actual: stride,
            });
        }
        let expected = stride
            .saturating_mul(height as usize - 1)
            .saturating_add(row);
        if pixels.len() < expected {
            return Err(RawFrameError::BufferTooSmall {
                expected,
                actual: pixels.len(),
            });
        }
        Ok(Self {
            pixels,
            width,
            height,
            stride,
            layout,
        })
    }

    fn row(&self, x: u32, y: u32, width: u32) -> &'a [u8] {
        assert!(x + width <= self.width && y < self.height);
        let start = y as usize * self.stride + x as usize * BYTES_PER_PIXEL;
        &self.pixels[start..start + width as usize * BYTES_PER_PIXEL]
    }

    fn write_rgb(&self, source: &[u8], out: &mut [u8]) {
        let pairs = out.chunks_exact_mut(3).zip(source.chunks_exact(BYTES_PER_PIXEL));
        match self.layout {
            PixelLayout::Bgra => {
                pairs.for_each(|(to, from)| to.copy_from_slice(&[from[2], from[1], from[0]]));
            }
            PixelLayout::Rgba => pairs.for_each(|(to, from)| to.copy_from_slice(&from[..3])),
        }
    }
}

impl Frame for RawFrame<'_> {
    fn dimensions(&self) -> (u32, u32) {
        (self.width, self.height)
    }

    fn rgb(&self, x: u32, y: u32) -> [u8; 3] {
        let pixel = self.row(x, y, 1);
        self.layout.channel_offsets().map(|offset| pixel[offset])
    }

    #[inline]
    fn packed(&self, x: u32, y: u32) -> u32 {
        // `row` costs region finding about a quarter of its time again; the index below still
        // stays inside the buffer.
        debug_assert!(x < self.width && y < self.height);
        let start = y as usize * self.stride + x as usize * BYTES_PER_PIXEL;
        let pixel = &self.pixels[start..start + BYTES_PER_PIXEL];
        let word = u32::from_le_bytes(pixel.try_into().expect("one pixel"));
        match self.layout {
            PixelLayout::Bgra => word & 0x00FF_FFFF,
            PixelLayout::Rgba => word.swap_bytes() >> 8,
        }
    }

    fn rgb_row<'a>(&'a self, x: u32, y: u32, width: u32, scratch: &'a mut Vec<u8>) -> &'a [u8] {
        scratch.resize(width as usize * 3, 0);
        self.write_rgb(self.row(x, y, width), scratch);
        scratch
    }

    fn pixel_rows(&self, rect: Rect) -> PixelRows<'_> {
        assert_inside(rect, self.width, self.height);
        let start = rect.y as usize * self.stride + rect.x as usize * BYTES_PER_PIXEL;
        PixelRows {
            bytes: &self.pixels[start.min(self.pixels.len())..],
            stride: self.stride,
            width: rect.width,
            height: rect.height,
            order: PixelOrder::FourByte(self.layout),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// One pixel, in the byte order a BGRA framebuffer stores pure red.
    const RED_BGRA: [u8; 4] = [0x00, 0x00, 0xFF, 0xFF];

    #[test]
    #[should_panic(expected = "rect outside the frame")]
    fn a_rect_whose_edge_overflows_is_refused() {
        RgbImage::new(4, 4).pixel_rows(Rect::new(u32::MAX, 0, 2, 2));
    }

    fn whole<F: Frame>(frame: &F) -> RgbImage {
        let (width, height) = frame.dimensions();
        frame.crop(Rect::new(0, 0, width, height))
    }

    fn bgra(pixels: &[u8], width: u32, height: u32) -> RgbImage {
        let stride = width as usize * 4;
        whole(&RawFrame::new(pixels, width, height, stride, PixelLayout::Bgra).expect("valid"))
    }

    #[test]
    fn bgra_channels_are_reordered_not_copied_through() {
        let frame = RawFrame::new(&RED_BGRA, 1, 1, 4, PixelLayout::Bgra).expect("valid");

        assert_eq!(frame.rgb(0, 0), [0xFF, 0x00, 0x00]);
        assert_eq!(whole(&frame).get_pixel(0, 0).0, [0xFF, 0x00, 0x00]);
    }

    #[test]
    fn rgba_channels_pass_through_in_order() {
        let frame = RawFrame::new(&RED_BGRA, 1, 1, 4, PixelLayout::Rgba).expect("valid");

        assert_eq!(frame.rgb(0, 0), [0x00, 0x00, 0xFF]);
        assert_eq!(whole(&frame).get_pixel(0, 0).0, [0x00, 0x00, 0xFF]);
    }

    #[test]
    fn packed_colours_match_an_rgb_image_in_both_layouts() {
        let (width, height, stride) = (5u32, 3u32, 28usize);
        let colours = RgbImage::from_fn(width, height, |x, y| {
            let i = (y * width + x) as u8;
            image::Rgb([i, i + 80, i + 160])
        });

        for layout in [PixelLayout::Bgra, PixelLayout::Rgba] {
            let mut pixels = vec![0xEE; stride * height as usize];
            for (x, y, colour) in colours.enumerate_pixels() {
                let [red, green, blue] = colour.0;
                let alpha = (x * 97 + y * 53 + 11) as u8;
                let bytes = match layout {
                    PixelLayout::Bgra => [blue, green, red, alpha],
                    PixelLayout::Rgba => [red, green, blue, alpha],
                };
                pixels[y as usize * stride + x as usize * 4..][..4].copy_from_slice(&bytes);
            }
            let frame = RawFrame::new(&pixels, width, height, stride, layout).expect("valid");

            for (x, y, colour) in colours.enumerate_pixels() {
                let [red, green, blue] = colour.0;
                let expected = u32::from_be_bytes([0, red, green, blue]);
                assert_eq!(frame.packed(x, y), expected, "{layout:?} at {x},{y}");
                assert_eq!(colours.packed(x, y), expected);
            }
        }
    }

    #[test]
    fn alpha_is_dropped_rather_than_multiplied_into_the_colour() {
        let transparent_red = [0x00, 0x00, 0xFF, 0x00];

        assert_eq!(bgra(&transparent_red, 1, 1).get_pixel(0, 0).0, [0xFF, 0x00, 0x00]);
    }

    #[test]
    fn a_padded_row_is_stepped_over() {
        let mut pixels = Vec::new();
        for row in 0..3u8 {
            pixels.extend_from_slice(&[row, 10, 20, 0, row, 11, 21, 0]);
            pixels.extend_from_slice(&[0xEE; 12]);
        }

        let frame = RawFrame::new(&pixels, 2, 3, 20, PixelLayout::Bgra).expect("valid");
        let rgb = frame.crop(Rect::new(1, 1, 1, 2));

        assert_eq!(rgb.as_raw(), &[21, 11, 1, 21, 11, 2]);
        assert_eq!(frame.rgb(0, 2), [20, 10, 2]);
    }

    #[test]
    fn the_last_row_needs_no_padding() {
        let pixels = [0u8; 20 + 8];

        assert!(RawFrame::new(&pixels, 2, 2, 20, PixelLayout::Bgra).is_ok());
        assert_eq!(
            RawFrame::new(&pixels[..27], 2, 2, 20, PixelLayout::Bgra).err(),
            Some(RawFrameError::BufferTooSmall { expected: 28, actual: 27 })
        );
    }

    #[test]
    fn a_stride_narrower_than_a_row_is_refused() {
        assert_eq!(
            RawFrame::new(&[0u8; 64], 2, 2, 7, PixelLayout::Bgra).err(),
            Some(RawFrameError::StrideTooNarrow { minimum: 8, actual: 7 })
        );
    }

    #[test]
    fn a_geometry_beyond_the_address_space_is_refused() {
        assert!(matches!(
            RawFrame::new(&[0u8; 8], 2, u32::MAX, usize::MAX, PixelLayout::Bgra),
            Err(RawFrameError::BufferTooSmall { .. })
        ));
    }

    #[test]
    fn a_zero_dimension_frame_is_empty_not_a_panic() {
        let refused = |pixels: &[u8], width, height| {
            RawFrame::new(pixels, width, height, 4, PixelLayout::Bgra).err()
        };

        assert_eq!(refused(&[], 0, 0), Some(RawFrameError::Empty));
        assert_eq!(refused(&RED_BGRA, 1, 0), Some(RawFrameError::Empty));
        assert_eq!(refused(&RED_BGRA, 0, 1), Some(RawFrameError::Empty));
    }

    #[test]
    fn a_short_buffer_is_refused_rather_than_read_past() {
        assert_eq!(
            RawFrame::new(&[0u8; 8], 2, 2, 8, PixelLayout::Bgra).err(),
            Some(RawFrameError::BufferTooSmall { expected: 16, actual: 8 })
        );
    }

    #[test]
    fn a_longer_buffer_is_accepted_and_its_tail_ignored() {
        let mut pixels = RED_BGRA.to_vec();
        pixels.extend_from_slice(&[0xAB; 64]);

        assert_eq!(bgra(&pixels, 1, 1).dimensions(), (1, 1));
    }
}
