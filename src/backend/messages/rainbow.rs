use std::{f64::consts::TAU, fmt::Write};
use unicode_segmentation::UnicodeSegmentation;

// Sample a circle in CIELAB at Element's lightness (75) and chroma (127).
// Convert from D65 XYZ to sRGB for the Matrix data-mx-color attribute.
fn color(angle: f64) -> [u8; 3] {
    let inverse_lab = |t: f64| {
        if t > 6.0 / 29.0 {
            t.powi(3)
        } else {
            (t - 4.0 / 29.0) * 3.0 * (6.0_f64 / 29.0).powi(2)
        }
    };
    let lightness = (75.0 + 16.0) / 116.0;
    let x = 0.9505 * inverse_lab(lightness + 127.0 * angle.cos() / 500.0);
    let y = inverse_lab(lightness);
    let z = 1.089 * inverse_lab(lightness - 127.0 * angle.sin() / 200.0);
    let linear = [
        3.24097 * x - 1.53738 * y - 0.49861 * z,
        -0.96924 * x + 1.87597 * y + 0.04156 * z,
        0.05563 * x - 0.20398 * y + 1.05697 * z,
    ];
    linear.map(|c| {
        let srgb = if c <= 0.0031308 {
            12.92 * c
        } else {
            1.055 * c.powf(1.0 / 2.4) - 0.055
        };
        (255.0 * srgb.clamp(0.0, 1.0)).round() as u8
    })
}

pub(super) fn html(text: &str) -> String {
    // Element spaces the colors by UTF-16 length but applies one per grapheme.
    let step = TAU / text.encode_utf16().count().max(1) as f64;
    let mut html = String::new();
    for (index, glyph) in text.graphemes(true).enumerate() {
        if glyph == " " {
            html.push(' ');
            continue;
        }
        if glyph == "\n" || glyph == "\r\n" {
            html.push_str("<br>");
            continue;
        }
        let [r, g, b] = color(index as f64 * step);
        write!(html, "<span data-mx-color=\"#{r:02x}{g:02x}{b:02x}\">").unwrap();
        for ch in glyph.chars() {
            match ch {
                '&' => html.push_str("&amp;"),
                '<' => html.push_str("&lt;"),
                '>' => html.push_str("&gt;"),
                _ => html.push(ch),
            }
        }
        html.push_str("</span>");
    }
    html
}

#[cfg(test)]
mod tests {
    #[test]
    fn keeps_joined_emoji_and_literal_markup() {
        let html = super::html("🐕‍🦺 <&>");
        assert!(html.starts_with("<span data-mx-color=\"#ff00be\">🐕‍🦺</span> "));
        assert_eq!(html.matches("data-mx-color").count(), 4);
        assert!(
            html.contains(">&lt;</span>")
                && html.contains(">&amp;</span>")
                && html.contains(">&gt;</span>")
        );
    }
}
