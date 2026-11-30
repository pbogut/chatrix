use anyhow::{Context, Result, ensure};
use rodio::cpal::{
    self, SampleFormat,
    traits::{DeviceTrait, HostTrait, StreamTrait},
};
use std::{
    sync::{Arc, Mutex},
    time::Duration,
};

pub(super) struct Capture {
    stream: cpal::Stream,
    samples: Arc<Mutex<Vec<f32>>>,
    error: Arc<Mutex<Option<String>>>,
    rate: u32,
    limit: usize,
}

impl Capture {
    pub fn start() -> Result<Self> {
        let device = cpal::default_host()
            .default_input_device()
            .context("no microphone available")?;
        let config = device.default_input_config().context("open microphone")?;
        let rate = config.sample_rate().0;
        ensure!(
            rate > 0 && config.channels() > 0,
            "invalid microphone format"
        );
        let samples = Arc::new(Mutex::new(Vec::new()));
        let error = Arc::new(Mutex::new(None));
        let limit = (rate as usize)
            .saturating_mul(300)
            .min(32 * 1024 * 1024 / size_of::<f32>());
        macro_rules! input {
            ($t:ty) => {
                input_stream::<$t>(
                    &device,
                    &config.config(),
                    samples.clone(),
                    error.clone(),
                    limit,
                )
            };
        }
        let stream = match config.sample_format() {
            SampleFormat::I8 => input!(i8),
            SampleFormat::I16 => input!(i16),
            SampleFormat::I24 => input!(cpal::I24),
            SampleFormat::I32 => input!(i32),
            SampleFormat::I64 => input!(i64),
            SampleFormat::U8 => input!(u8),
            SampleFormat::U16 => input!(u16),
            SampleFormat::U32 => input!(u32),
            SampleFormat::U64 => input!(u64),
            SampleFormat::F32 => input!(f32),
            SampleFormat::F64 => input!(f64),
            format => anyhow::bail!("unsupported microphone format {format}"),
        }
        .context("start microphone input")?;
        stream.play().context("start microphone")?;
        Ok(Self {
            stream,
            samples,
            error,
            rate,
            limit,
        })
    }

    pub fn elapsed(&self) -> Duration {
        Duration::from_secs_f64(self.samples.lock().unwrap().len() as f64 / self.rate as f64)
    }

    pub fn finished(&self) -> bool {
        self.samples.lock().unwrap().len() == self.limit || self.error.lock().unwrap().is_some()
    }

    pub fn stop(self) -> Result<(Vec<f32>, u32)> {
        drop(self.stream);
        if let Some(error) = self.error.lock().unwrap().take() {
            anyhow::bail!("microphone input: {error}");
        }
        Ok((
            std::mem::take(&mut *self.samples.lock().unwrap()),
            self.rate,
        ))
    }
}

fn input_stream<T: cpal::SizedSample>(
    device: &cpal::Device,
    config: &cpal::StreamConfig,
    samples: Arc<Mutex<Vec<f32>>>,
    error: Arc<Mutex<Option<String>>>,
    limit: usize,
) -> Result<cpal::Stream, cpal::BuildStreamError>
where
    f32: cpal::FromSample<T>,
{
    let channels = usize::from(config.channels);
    device.build_input_stream(
        config,
        move |input: &[T], _| {
            let mut samples = samples.lock().unwrap();
            let available = limit.saturating_sub(samples.len());
            samples.extend(input.chunks_exact(channels).take(available).map(|frame| {
                frame.iter().map(|s| s.to_sample::<f32>()).sum::<f32>() / channels as f32
            }));
        },
        move |err| *error.lock().unwrap() = Some(err.to_string()),
        None,
    )
}
