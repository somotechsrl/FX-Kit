//! The audio cards of macOS, read from CoreAudio.
use crate::runtime::{AudioDevice, CORE_AUDIO};
use std::{collections::BTreeMap, ffi::c_void, ptr::null};

type Object = u32;
#[repr(C)]
struct Address {
    selector: u32,
    scope: u32,
    element: u32,
}
/// `AudioBuffer`, of which only the channel count is read.
#[repr(C)]
struct Buffer {
    channels: u32,
    size: u32,
    data: *mut c_void,
}
#[link(name = "CoreAudio", kind = "framework")]
unsafe extern "C" {
    fn AudioObjectGetPropertyDataSize(
        object: Object,
        address: *const Address,
        qualifier_size: u32,
        qualifier: *const c_void,
        size: *mut u32,
    ) -> i32;
    fn AudioObjectGetPropertyData(
        object: Object,
        address: *const Address,
        qualifier_size: u32,
        qualifier: *const c_void,
        size: *mut u32,
        data: *mut c_void,
    ) -> i32;
}
#[link(name = "CoreFoundation", kind = "framework")]
unsafe extern "C" {
    fn CFStringGetCString(string: *const c_void, buffer: *mut u8, size: isize, encoding: u32)
    -> u8;
    fn CFRelease(object: *const c_void);
}
const SYSTEM: Object = 1;
const UTF8: u32 = 0x0800_0100;
const GLOBAL: u32 = u32::from_be_bytes(*b"glob");
const INPUT: u32 = u32::from_be_bytes(*b"inpt");
const OUTPUT: u32 = u32::from_be_bytes(*b"outp");

/// A property as raw words, aligned for every type read here.
fn property(object: Object, selector: &[u8; 4], scope: u32) -> Option<(Vec<u64>, usize)> {
    let address = Address {
        selector: u32::from_be_bytes(*selector),
        scope,
        element: 0,
    };
    let mut size = 0;
    // SAFETY: address and size are valid; the buffer holds at least `size` bytes.
    unsafe {
        if AudioObjectGetPropertyDataSize(object, &address, 0, null(), &mut size) != 0 {
            return None;
        }
        let mut data = vec![0u64; (size as usize).div_ceil(8).max(1)];
        let status = AudioObjectGetPropertyData(
            object,
            &address,
            0,
            null(),
            &mut size,
            data.as_mut_ptr().cast(),
        );
        (status == 0).then_some((data, size as usize))
    }
}
fn objects(object: Object, selector: &[u8; 4]) -> Vec<Object> {
    let Some((data, size)) = property(object, selector, GLOBAL) else {
        return vec![];
    };
    data.iter()
        .flat_map(|word| [*word as u32, (*word >> 32) as u32])
        .take(size / 4)
        .collect()
}
fn text(object: Object, selector: &[u8; 4]) -> Option<String> {
    let (data, size) = property(object, selector, GLOBAL)?;
    let string = data[0] as *const c_void;
    if size != 8 || string.is_null() {
        return None;
    }
    let mut buffer = [0u8; 1024];
    // SAFETY: the property is a CFString owned by the caller.
    let read = unsafe {
        let read = CFStringGetCString(string, buffer.as_mut_ptr(), buffer.len() as isize, UTF8);
        CFRelease(string);
        read
    };
    let end = buffer.iter().position(|b| *b == 0)?;
    (read != 0).then(|| String::from_utf8_lossy(&buffer[..end]).into_owned())
}
fn channels(object: Object, scope: u32) -> u32 {
    let Some((data, size)) = property(object, b"slay", scope) else {
        return 0;
    };
    // AudioBufferList: the buffer count, then the buffers from the next word.
    let count = (data[0] as u32 as usize).min(size.saturating_sub(8) / size_of::<Buffer>());
    // SAFETY: `count` buffers fit in the data returned, aligned to 8 bytes.
    let buffers =
        unsafe { std::slice::from_raw_parts(data.as_ptr().add(1).cast::<Buffer>(), count) };
    buffers.iter().map(|b| b.channels).sum()
}
/// The connected cards with their CoreAudio identifier, which JACK takes.
pub fn devices() -> Vec<(String, AudioDevice)> {
    let default = |selector| objects(SYSTEM, selector).first().copied();
    let (input, output) = (default(b"dIn "), default(b"dOut"));
    let mut names = BTreeMap::<String, u32>::new();
    objects(SYSTEM, b"dev#")
        .into_iter()
        .filter_map(|id| {
            let uid = text(id, b"uid ")?;
            let mut name = text(id, b"lnam")?;
            // The aggregate device JACK makes of two cards is not a card.
            if uid.starts_with("com.grame.") {
                return None;
            }
            // Two cards of the same model.
            let same = names.entry(name.clone()).or_default();
            *same += 1;
            if *same > 1 {
                name = format!("{name} #{same}");
            }
            let rate = property(id, b"nsrt", GLOBAL).map(|(data, _)| f64::from_bits(data[0]));
            let mut headings = vec![];
            if input == Some(id) {
                headings.push("[ Default Input ]".to_owned());
            }
            if output == Some(id) {
                headings.push("[ Default Output ]".to_owned());
            }
            Some((
                uid,
                AudioDevice {
                    name: format!("{CORE_AUDIO}{name}"),
                    inputs: channels(id, INPUT),
                    outputs: channels(id, OUTPUT),
                    rate: rate.filter(|r| *r >= 8000.).map(|r| r.round() as u32),
                    headings,
                },
            ))
        })
        .collect()
}
