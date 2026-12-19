//! ALSA subscriptions owned by this runtime; device discovery never changes global routes.
pub use alsa::seq::Addr;
use alsa::{
    Seq,
    seq::{
        ClientIter, MidiEvent, PortCap, PortIter, PortSubscribe, PortSubscribeIter, PortType,
        QuerySubsType,
    },
};
use anyhow::{Result, ensure};
use fx_kit_core::midi::MidiFrames;
use std::ffi::CString;
pub struct Midi {
    seq: Seq,
    port: i32,
    encoder: MidiEvent,
    decoder: MidiEvent,
    frames: MidiFrames,
}
impl Midi {
    pub fn new(name: &str) -> Result<Self> {
        Self::with_port(name, "FX-Kit control")
    }
    pub fn with_port(name: &str, port_name: &str) -> Result<Self> {
        let seq = Seq::open(None, None, true)?;
        seq.set_client_name(&CString::new(name)?)?;
        let port = seq.create_simple_port(
            &CString::new(port_name)?,
            PortCap::READ | PortCap::WRITE | PortCap::SUBS_READ | PortCap::SUBS_WRITE,
            PortType::APPLICATION,
        )?;
        let decoder = MidiEvent::new(65536)?;
        decoder.enable_running_status(false);
        Ok(Self {
            seq,
            port,
            encoder: MidiEvent::new(65536)?,
            decoder,
            frames: MidiFrames::default(),
        })
    }
    pub fn address(&self) -> Result<Addr> {
        Ok(Addr {
            client: self.seq.client_id()?,
            port: self.port,
        })
    }
    pub fn subscribers(&self) -> Result<Vec<Addr>> {
        Ok(alsa::seq::PortSubscribeIter::new(
            &self.seq,
            self.address()?,
            alsa::seq::QuerySubsType::READ,
        )
        .map(|p| p.get_dest())
        .collect())
    }
    pub fn devices(&self, names: &[String]) -> Vec<Addr> {
        self.sources(names, false)
    }
    pub fn sources(&self, names: &[String], allow_virtual: bool) -> Vec<Addr> {
        ClientIter::new(&self.seq)
            .filter(|c| {
                (allow_virtual || c.get_card().is_ok())
                    && names
                        .iter()
                        .any(|name| c.get_name().is_ok_and(|n| n == name))
            })
            .flat_map(|c| {
                PortIter::new(&self.seq, c.get_client())
                    .filter(|p| {
                        p.get_capability()
                            .contains(PortCap::READ | PortCap::SUBS_READ)
                    })
                    .map(|p| p.addr())
                    .collect::<Vec<_>>()
            })
            .collect()
    }
    /// Names of the MIDI devices that can be read, for the pedal selector.
    pub fn input_names(&self, allow_virtual: bool) -> Vec<String> {
        let own = self.seq.client_id().ok();
        let mut names: Vec<String> = ClientIter::new(&self.seq)
            .filter(|c| {
                Some(c.get_client()) != own
                    && (allow_virtual || c.get_card().is_ok())
                    && PortIter::new(&self.seq, c.get_client()).any(|p| {
                        p.get_capability()
                            .contains(PortCap::READ | PortCap::SUBS_READ)
                    })
            })
            .filter_map(|c| c.get_name().ok().map(str::to_owned))
            .collect();
        names.sort();
        names.dedup();
        names
    }
    pub fn clients_present(&self, names: &[String]) -> bool {
        ClientIter::new(&self.seq).any(|c| {
            names
                .iter()
                .any(|name| c.get_name().is_ok_and(|n| n == name))
        })
    }
    /// Reads the kernel state: unplugging a device drops its subscription, even
    /// when the device returns later with the same client and port numbers.
    pub fn subscribed(&self, source: Addr) -> bool {
        self.address().is_ok_and(|own| {
            PortSubscribeIter::new(&self.seq, own, QuerySubsType::WRITE)
                .any(|s| s.get_sender() == source)
        })
    }
    /// Listens to `source` and keeps a write connection to it: a kernel MIDI
    /// port opens its output only while someone is connected for writing, so
    /// without it direct sends fail with "No such device".
    pub fn subscribe(&mut self, source: Addr) -> Result<()> {
        let own = self.address()?;
        if !self.subscribed(source) {
            let subscription = PortSubscribe::empty()?;
            subscription.set_sender(source);
            subscription.set_dest(own);
            self.seq.subscribe_port(&subscription)?;
        }
        if !PortSubscribeIter::new(&self.seq, own, QuerySubsType::READ)
            .any(|s| s.get_dest() == source)
        {
            let subscription = PortSubscribe::empty()?;
            subscription.set_sender(own);
            subscription.set_dest(source);
            self.seq.subscribe_port(&subscription)?;
        }
        Ok(())
    }
    pub fn send(&mut self, target: Addr, bytes: &[u8]) -> Result<()> {
        ensure!(
            !bytes.is_empty() && bytes.len() <= 65536,
            "Messaggio MIDI non valido"
        );
        self.encoder.reset_encode();
        let mut offset = 0;
        while offset < bytes.len() {
            let (count, event) = self.encoder.encode(&bytes[offset..])?;
            ensure!(count > 0, "Codifica MIDI incompleta");
            offset += count;
            if let Some(mut event) = event {
                event.set_source(self.port);
                event.set_dest(target);
                event.set_direct();
                self.seq.event_output_direct(&mut event)?;
            }
        }
        Ok(())
    }
    pub fn discard(&mut self) -> Result<()> {
        let _ = self.pending()?;
        self.frames = MidiFrames::default();
        Ok(())
    }
    pub fn pending(&mut self) -> Result<Vec<(Addr, Vec<u8>)>> {
        let mut result = vec![];
        let mut input = self.seq.input();
        let mut bytes = [0u8; 65536];
        for _ in 0..256 {
            if input.event_input_pending(true)? == 0 {
                break;
            }
            let mut event = input.event_input()?;
            let source = event.get_source();
            let Ok(count) = self.decoder.decode(&mut bytes, &mut event) else {
                continue;
            };
            if count > 0 {
                for frame in self.frames.feed(&bytes[..count])? {
                    result.push((source, frame));
                }
            }
        }
        Ok(result)
    }
}

// The safe ALSA wrapper does not expose client PIDs. Keep this small read-only query
// separate from MIDI transport, with explicit ownership of both native allocations.
#[link(name = "asound")]
unsafe extern "C" {
    fn snd_seq_open(
        handle: *mut *mut std::ffi::c_void,
        name: *const std::ffi::c_char,
        streams: i32,
        mode: i32,
    ) -> i32;
    fn snd_seq_close(handle: *mut std::ffi::c_void) -> i32;
    fn snd_seq_client_info_malloc(info: *mut *mut std::ffi::c_void) -> i32;
    fn snd_seq_client_info_free(info: *mut std::ffi::c_void);
    fn snd_seq_get_any_client_info(
        handle: *mut std::ffi::c_void,
        client: i32,
        info: *mut std::ffi::c_void,
    ) -> i32;
    fn snd_seq_client_info_get_pid(info: *const std::ffi::c_void) -> i32;
}
struct PidQuery {
    handle: *mut std::ffi::c_void,
    info: *mut std::ffi::c_void,
}
impl PidQuery {
    fn new() -> Result<Self> {
        let mut query = Self {
            handle: std::ptr::null_mut(),
            info: std::ptr::null_mut(),
        };
        ensure!(
            unsafe { snd_seq_open(&mut query.handle, c"default".as_ptr(), 3, 1) } >= 0,
            "ALSA non disponibile"
        );
        ensure!(
            unsafe { snd_seq_client_info_malloc(&mut query.info) } >= 0,
            "Informazioni ALSA non disponibili"
        );
        Ok(query)
    }
    fn pid(&self, client: i32) -> Option<u32> {
        (unsafe { snd_seq_get_any_client_info(self.handle, client, self.info) } >= 0)
            .then(|| unsafe { snd_seq_client_info_get_pid(self.info) } as u32)
    }
}
impl Drop for PidQuery {
    fn drop(&mut self) {
        if !self.info.is_null() {
            unsafe { snd_seq_client_info_free(self.info) };
        }
        if !self.handle.is_null() {
            unsafe { snd_seq_close(self.handle) };
        }
    }
}
impl Midi {
    pub fn application_input(&self, pid: u32, name: &str) -> Result<Addr> {
        let query = PidQuery::new()?;
        let mut targets = vec![];
        for client in ClientIter::new(&self.seq) {
            if query.pid(client.get_client()) != Some(pid) {
                continue;
            }
            for port in PortIter::new(&self.seq, client.get_client()) {
                if port.get_capability().contains(PortCap::WRITE)
                    && port.get_name().is_ok_and(|n| n == name)
                {
                    targets.push(port.addr());
                }
            }
        }
        ensure!(
            targets.len() == 1,
            "Ingresso MIDI dell’editor non disponibile"
        );
        Ok(targets[0])
    }
}
