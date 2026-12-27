//! One model input, as pixels.

use image::RgbImage;

use crate::preprocess::{MEAN, STD};
use crate::raw::{Frame, PixelLayout, PixelOrder, PixelRows};
use crate::regions::Rect;

pub const TILE_BYTES_PER_PIXEL: usize = 4;

/// A square of pixels, rows packed, each pixel blue, green, red and an unused fourth byte.
#[derive(Clone)]
pub struct Tile {
    size: u32,
    bgra: Vec<u8>,
}

impl Tile {
    /// Panics on an image that is not square.
    pub fn from_rgb(image: &RgbImage) -> Self {
        assert_eq!(image.width(), image.height(), "a tile is square");
        let size = image.width();
        Self::from_rows(image.pixel_rows(Rect::new(0, 0, size, size)), 0, 0, size)
    }

    /// The `size` square at `(x, y)`. Blue-first rows are copied as they are.
    pub(crate) fn from_rows(rows: PixelRows<'_>, x: u32, y: u32, size: u32) -> Self {
        let step = rows.order.bytes_per_pixel();
        let start = x as usize * step;
        let length = size as usize * TILE_BYTES_PER_PIXEL;
        let mut bgra = Vec::with_capacity(size as usize * length);
        let [red, green, blue] = rows.order.channel_offsets();
        for row in y..y + size {
            let from = &rows.row(row)[start..start + size as usize * step];
            if rows.order == PixelOrder::FourByte(PixelLayout::Bgra) {
                bgra.extend_from_slice(from);
            } else {
                for pixel in from.chunks_exact(step) {
                    bgra.extend_from_slice(&[pixel[blue], pixel[green], pixel[red], 255]);
                }
            }
        }
        Self { size, bgra }
    }

    pub fn size(&self) -> u32 {
        self.size
    }

    pub fn bgra(&self) -> &[u8] {
        &self.bgra
    }

    /// Normalised planar RGB floats, for a model that does not normalise its own input.
    pub fn to_tensor(&self) -> Vec<f32> {
        let pixel_count = self.bgra.len() / TILE_BYTES_PER_PIXEL;
        let mut tensor = vec![0.0f32; 3 * pixel_count];
        for (index, pixel) in self.bgra.chunks_exact(TILE_BYTES_PER_PIXEL).enumerate() {
            for channel in 0..3 {
                let scaled = f32::from(pixel[2 - channel]) / 255.0;
                tensor[channel * pixel_count + index] = (scaled - MEAN[channel]) / STD[channel];
            }
        }
        tensor
    }
}

impl std::fmt::Debug for Tile {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        // The pixels are screen content and stay out of logs.
        f.debug_struct("Tile").field("size", &self.size).finish_non_exhaustive()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::raw::RawFrame;
    use image::Rgb;

    fn tile() -> Tile {
        Tile::from_rgb(&RgbImage::from_fn(2, 2, |x, y| Rgb([(x + 2 * y) as u8 + 10, 20, 30])))
    }

    #[test]
    fn pixels_are_stored_blue_first_row_by_row() {
        assert_eq!(tile().bgra()[..8], [30, 20, 10, 255, 30, 20, 11, 255]);
        assert_eq!(tile().bgra()[8..12], [30, 20, 12, 255]);
        assert_eq!(tile().size(), 2);
    }

    #[test]
    fn a_rectangle_of_any_order_becomes_blue_first() {
        let width = 3;
        for layout in [PixelLayout::Bgra, PixelLayout::Rgba] {
            let mut bytes = vec![0; (width * 4 + 5) * 3];
            for (y, line) in bytes.chunks_mut(width * 4 + 5).enumerate() {
                for x in 0..width {
                    let [red, green, blue] = [10 * y as u8 + x as u8, 100, 200];
                    let pixel = match layout {
                        PixelLayout::Bgra => [blue, green, red, 7],
                        PixelLayout::Rgba => [red, green, blue, 7],
                    };
                    line[x * 4..][..4].copy_from_slice(&pixel);
                }
            }
            let frame = RawFrame::new(&bytes, 3, 3, width * 4 + 5, layout).unwrap();

            let tile = Tile::from_rows(frame.pixel_rows(Rect::new(0, 0, 3, 3)), 1, 1, 2);

            let colours: Vec<[u8; 3]> = tile
                .bgra()
                .chunks_exact(4)
                .map(|pixel| [pixel[0], pixel[1], pixel[2]])
                .collect();
            assert_eq!(colours, [11, 12, 21, 22].map(|red| [200, 100, red]), "{layout:?}");
        }
    }

    #[test]
    fn the_tensor_is_planar_rgb_and_normalised() {
        let tensor = tile().to_tensor();

        let normalised = |value: u8, channel: usize| {
            (f32::from(value) / 255.0 - MEAN[channel]) / STD[channel]
        };
        assert_eq!(tensor.len(), 12);
        assert_eq!(tensor[1], normalised(11, 0));
        assert_eq!(tensor[4], normalised(20, 1));
        assert_eq!(tensor[8], normalised(30, 2));
    }

    #[test]
    fn debug_output_holds_no_pixels() {
        assert_eq!(format!("{:?}", tile()), "Tile { size: 2, .. }");
    }
}
