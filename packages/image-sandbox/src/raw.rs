//! Raw framebuffer input, for callers that never had an encoded image.
//!
//! [`crate::sandbox::ImageSandbox::check`] takes encoded bytes because its first
//! caller is `mitm-proxy`, which is holding an HTTP response body. The screen
//! path has no encoded form: `ScreenCaptureKit` hands the macOS daemon a BGRA
//! framebuffer whose rows may be padded. [`RawFrame`] reads it where it lies,
//! and only the regions that are scored are copied out as RGB.
//!
//! Alpha is never read: the classifier's input tensor is RGB, and a scaled
//! screen capture does not keep alpha opaque.

use image::{RgbImage, imageops};

use crate::regions::Rect;

/// The colours of a frame, however its bytes are laid out.
pub trait Frame {
    fn dimensions(&self) -> (u32, u32);

    /// Red, green and blue of one pixel inside the frame.
    fn rgb(&self, x: u32, y: u32) -> [u8; 3];

    /// Three bytes a pixel for `width` pixels of row `y` from `x`. `scratch` holds them when the
    /// frame does not store them that way.
    fn rgb_row<'a>(&'a self, x: u32, y: u32, width: u32, scratch: &'a mut Vec<u8>) -> &'a [u8];

    fn crop(&self, rect: Rect) -> RgbImage;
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

    fn crop(&self, rect: Rect) -> RgbImage {
        imageops::crop_imm(self, rect.x, rect.y, rect.width, rect.height).to_image()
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

    fn rgb_row<'a>(&'a self, x: u32, y: u32, width: u32, scratch: &'a mut Vec<u8>) -> &'a [u8] {
        scratch.resize(width as usize * 3, 0);
        self.write_rgb(self.row(x, y, width), scratch);
        scratch
    }

    fn crop(&self, rect: Rect) -> RgbImage {
        let length = rect.width as usize * 3;
        let mut rgb = vec![0; length * rect.height as usize];
        if length > 0 {
            for (y, out) in (rect.y..).zip(rgb.chunks_exact_mut(length)) {
                self.write_rgb(self.row(rect.x, y, rect.width), out);
            }
        }
        RgbImage::from_raw(rect.width, rect.height, rgb)
            .expect("rgb buffer is width * height * 3 by construction")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// One pixel, in the byte order a BGRA framebuffer stores pure red.
    const RED_BGRA: [u8; 4] = [0x00, 0x00, 0xFF, 0xFF];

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
