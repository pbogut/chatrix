use anyhow::{Context, Result, ensure};
use matrix_sdk::attachment::BaseAudioInfo;
use ogg::{PacketWriteEndInfo, PacketWriter};
use opusic_c::{Application, Channels, Encoder, SampleRate};
use rodio::{buffer::SamplesBuffer, source::UniformSourceIterator};
use std::{sync::Arc, time::Duration};

pub struct Clip {
    pub bytes: Arc<Vec<u8>>,
    pub info: BaseAudioInfo,
}

impl Clip {
    pub fn listen(&self) -> Result<(rodio::OutputStream, rodio::Sink)> {
        let source = super::audio::opus_source(self.bytes.as_ref().clone())?;
        let mut output =
            rodio::OutputStreamBuilder::open_default_stream().context("open audio output")?;
        output.log_on_drop(false);
        let sink = rodio::Sink::connect_new(output.mixer());
        sink.append(source);
        Ok((output, sink))
    }
    pub fn encode(samples: Vec<f32>, rate: u32) -> Result<Self> {
        ensure!(
            !samples.is_empty() && rate > 0,
            "the microphone did not produce any samples"
        );
        let duration = Duration::from_secs_f64(samples.len() as f64 / f64::from(rate));
        let waveform = samples
            .chunks(samples.len().div_ceil(100))
            .map(|chunk| {
                chunk
                    .iter()
                    .fold(0.0_f32, |level, s| level.max(s.abs()))
                    .min(1.0)
            })
            .collect();
        let count = (samples.len() as u64 * 48000).div_ceil(rate.into());
        let mut pcm = UniformSourceIterator::new(SamplesBuffer::new(1, rate, samples), 1, 48000);
        let mut encoder = Encoder::new(Channels::Mono, SampleRate::Hz48000, Application::Voip)
            .map_err(|e| anyhow::anyhow!("create Opus encoder: {e:?}"))?;
        let skip = encoder
            .get_look_ahead()
            .map_err(|e| anyhow::anyhow!("Opus lookahead: {e:?}"))?;
        let end = count + u64::from(skip);
        let mut head = b"OpusHead\x01\x01".to_vec();
        head.extend(u16::try_from(skip)?.to_le_bytes());
        head.extend(rate.to_le_bytes());
        head.extend([0, 0, 0]);
        let serial = getrandom::u32()?;
        let mut bytes = Vec::new();
        let mut writer = PacketWriter::new(&mut bytes);
        writer.write_packet(head, serial, PacketWriteEndInfo::EndPage, 0)?;
        writer.write_packet(
            b"OpusTags\x07\0\0\0Chatrix\0\0\0\0".as_slice(),
            serial,
            PacketWriteEndInfo::EndPage,
            0,
        )?;
        // Encode 20 ms packets. The last page's granule trims encoder padding.
        let mut position = 0;
        while position < end {
            let frame: [f32; 960] = std::array::from_fn(|_| pcm.next().unwrap_or(0.0));
            let mut packet = [0; 1275];
            let len = encoder
                .encode_float_to_slice(&frame, &mut packet)
                .map_err(|e| anyhow::anyhow!("encode Opus packet: {e:?}"))?;
            position = (position + frame.len() as u64).min(end);
            let page = if position == end {
                PacketWriteEndInfo::EndStream
            } else {
                PacketWriteEndInfo::NormalPacket
            };
            writer.write_packet(packet[..len].to_vec(), serial, page, position)?;
        }
        drop(writer);
        let size = bytes.len().try_into().context("voice message too large")?;
        Ok(Self {
            bytes: Arc::new(bytes),
            info: BaseAudioInfo {
                duration: Some(duration),
                waveform: Some(waveform),
                size: Some(size),
            },
        })
    }
}
