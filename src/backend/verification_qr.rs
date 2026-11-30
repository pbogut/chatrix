use anyhow::{ensure, Context, Result};
use matrix_sdk::encryption::verification::{QrVerification, QrVerificationData};
use matrix_sdk::ruma::events::key::verification::VerificationMethod;
use std::{io::Cursor, path::Path, sync::Arc};

pub(super) fn methods() -> Vec<VerificationMethod> {
    use VerificationMethod::*;
    vec![QrCodeShowV1, QrCodeScanV1, ReciprocateV1]
}

pub(super) fn image(qr: &QrVerification) -> Result<Arc<gpui::Image>> {
    render(&qr.to_qr_code()?)
}

pub(super) fn render(
    code: &matrix_sdk_crypto::matrix_sdk_qrcode::qrcode::QrCode,
) -> Result<Arc<gpui::Image>> {
    let modules = code.width() as u32;
    let scale = 4;
    let side = (modules + 8) * scale;
    let image = image::GrayImage::from_fn(side, side, |x, y| {
        let (x, y) = (x / scale, y / scale);
        let value = if (4..modules + 4).contains(&x) && (4..modules + 4).contains(&y) {
            code[((x - 4) as usize, (y - 4) as usize)].select(0, 255)
        } else {
            255
        };
        image::Luma([value])
    });
    let mut bytes = Cursor::new(Vec::new());
    image.write_to(&mut bytes, image::ImageFormat::Png)?;
    Ok(Arc::new(gpui::Image::from_bytes(
        gpui::ImageFormat::Png,
        bytes.into_inner(),
    )))
}

pub(super) fn decode(path: &Path) -> Result<QrVerificationData> {
    QrVerificationData::from_bytes(read_bytes(path)?)
        .context("this is not a Matrix verification QR code")
}

pub(super) fn read_bytes(path: &Path) -> Result<Vec<u8>> {
    let (_, bytes) = crate::media::read_chosen_file(path)?;
    let mut reader = image::ImageReader::new(Cursor::new(bytes)).with_guessed_format()?;
    let mut limits = image::Limits::default();
    limits.max_image_width = Some(4096);
    limits.max_image_height = Some(4096);
    limits.max_alloc = Some(64 << 20);
    reader.limits(limits);
    let mut image = rqrr::PreparedImage::prepare(reader.decode()?.into_luma8());
    let mut decoded = None;
    for grid in image.detect_grids() {
        let mut bytes = Vec::new();
        if grid.decode_to(&mut bytes).is_ok() {
            ensure!(
                decoded.is_none(),
                "choose an image containing just one QR code"
            );
            decoded = Some(bytes);
        }
    }
    decoded.context("no readable QR code found in this image")
}
