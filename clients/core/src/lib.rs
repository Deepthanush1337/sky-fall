//! Shared core of the Skyfall Windows and Linux clients.
//!
//! Everything here is OS-neutral and runs on any machine: the wire protocol,
//! the session, the command grammar and event planning, the safety and
//! privacy rules, and fake OS backends. The `skyfall-windows` and
//! `skyfall-linux` crates add the real capture, accessibility and input
//! backends behind the traits in [`backend`].

pub mod backend;
pub mod consent;
pub mod disclosure;
pub mod fakes;
pub mod firewall;
pub mod lines;
pub mod media;
pub mod owner;
pub mod plan;
pub mod privacy;
pub use skyfall_protocol as protocol;
pub mod runner;
pub mod safety;
pub mod session;
mod terminal;
pub mod transport;

pub use session::{Client, ClientConfig};
