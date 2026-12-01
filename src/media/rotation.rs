use anyhow::{ensure, Context, Result};
use image::{imageops, ImageBuffer, Luma, Pixel};
use std::{borrow::Cow, io::Cursor};

/// Turns clockwise, in display coordinates. Callers pass 1, 2 or 3.
fn rotate<P: Pixel + 'static>(
    pixels: &ImageBuffer<P, Vec<P::Subpixel>>,
    turns: u8,
) -> ImageBuffer<P, Vec<P::Subpixel>> {
    match turns {
        1 => imageops::rotate90(pixels),
        2 => imageops::rotate180(pixels),
        3 => imageops::rotate270(pixels),
        _ => unreachable!("invalid image orientation"),
    }
}

pub(super) fn png(bytes: &[u8], turns: u8) -> Result<Vec<u8>> {
    // Chatrix generated this PNG from the bounded display copy.
    let pixels = image::load_from_memory_with_format(bytes, image::ImageFormat::Png)?.into_rgba8();
    let mut output = Cursor::new(Vec::new());
    rotate(&pixels, turns).write_to(&mut output, image::ImageFormat::Png)?;
    Ok(output.into_inner())
}

pub(super) fn gif(bytes: &[u8], turns: u8) -> Result<Vec<u8>> {
    // Only checked_gif output reaches here. Rotate the palette indices in
    // each frame rectangle, retaining its disposal method and delay.
    let mut reader = gif::DecodeOptions::new().read_info(bytes)?;
    let (width, height) = (reader.width(), reader.height());
    let flipped = turns % 2 == 1;
    let (w, h) = if flipped {
        (height, width)
    } else {
        (width, height)
    };
    let mut encoder = gif::Encoder::new(Vec::new(), w, h, reader.global_palette().unwrap_or(&[]))?;
    while let Some(frame) = reader.read_next_frame()? {
        ensure!(
            u32::from(frame.left) + u32::from(frame.width) <= u32::from(width)
                && u32::from(frame.top) + u32::from(frame.height) <= u32::from(height),
            "GIF frame outside canvas"
        );
        let right = width - frame.left - frame.width;
        let bottom = height - frame.top - frame.height;
        let (left, top) = match turns {
            1 => (bottom, frame.left),
            2 => (right, bottom),
            3 => (frame.top, right),
            _ => unreachable!("invalid image orientation"),
        };
        let mut next = frame.clone();
        let pixels = ImageBuffer::<Luma<u8>, _>::from_raw(
            frame.width.into(),
            frame.height.into(),
            std::mem::take(&mut next.buffer).into_owned(),
        )
        .context("invalid GIF palette indices")?;
        (next.left, next.top) = (left, top);
        if flipped {
            std::mem::swap(&mut next.width, &mut next.height);
        }
        next.interlaced = false;
        next.buffer = Cow::Owned(rotate(&pixels, turns).into_raw());
        encoder.write_frame(&next)?;
    }
    encoder.set_repeat(reader.repeat())?;
    Ok(encoder.into_inner()?)
}

#[cfg(test)]
mod tests {
    use super::*;
    use image::{codecs::gif::GifDecoder, AnimationDecoder};

    #[test]
    fn partial_gif_frames_keep_their_position_transparency_and_delay() -> Result<()> {
        let mut encoder = gif::Encoder::new(Vec::new(), 5, 3, &[0, 0, 0, 255, 0, 0, 0, 255, 0])?;
        for (left, top, delay) in [(0, 1, 3), (2, 0, 7)] {
            encoder.write_frame(&gif::Frame {
                left,
                top,
                delay,
                width: 3,
                height: 2,
                transparent: Some(0),
                dispose: gif::DisposalMethod::Background,
                buffer: Cow::Borrowed(&[1, 2, 0, 0, 1, 2]),
                ..Default::default()
            })?;
        }
        let original = encoder.into_inner()?;
        let frames = |bytes| {
            GifDecoder::new(Cursor::new(bytes))?
                .into_frames()
                .collect_frames()
        };
        let before = frames(original.clone())?;
        for turns in 1..=3 {
            let after = frames(gif(&original, turns)?)?;
            assert_eq!(before.len(), after.len());
            for (a, b) in before.iter().zip(after) {
                assert_eq!(a.delay(), b.delay());
                assert_eq!(rotate(a.buffer(), turns), b.into_buffer());
            }
        }
        Ok(())
    }
}
