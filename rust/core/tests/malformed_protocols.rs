//! Malformed incoming hardware packets must return errors, never panic.
use fx_kit_core::{osc::Message, pocket, zoom};
use proptest::prelude::*;
proptest! {
 #[test]
 fn arbitrary_osc_is_bounded(bytes in prop::collection::vec(any::<u8>(),0..1024)) {let _=Message::decode(&bytes);}
 #[test]
 fn arbitrary_pocket_is_bounded(bytes in prop::collection::vec(any::<u8>(),0..1024)) {let _=pocket::parse_frame(&bytes);let _=pocket::parse_dump(&bytes);}
 #[test]
 fn arbitrary_zoom_is_bounded(bytes in prop::collection::vec(any::<u8>(),0..1024)) {let _=zoom::decode_patch(&bytes,9);}
}
