# The emulator for the browser

`dingbat.wasm` is [Dingbat](https://github.com/mattrbeck/dingbat) by Matthew Beck (MIT licence, see
[LICENCES.txt](../engine/LICENCES.txt)). It is plain WebAssembly: it needs nothing from the browser, not even
a clock, and gets the time of day with every frame.

| | |
|---|---|
| Source | commit `de75a843b9108fd8d76714e9a96f3454d5a7065d` |
| Change | `dingbat/one-copy.patch`: a DS game is in the memory once instead of twice |
| Around it | `dingbat/src/lib.rs` |
| Made with | Rust 1.100.1 on Windows, libraries as in `dingbat/Cargo.lock` |
| Size | 2,431,065 bytes |
| SHA-256 | `6b28bec68ff09a1ada98160364f5102eb2cc432348c8148ea078ec3d38617080` |

To build it again (about a minute; it needs Git and the network):

```sh
rustup target add wasm32-unknown-unknown
RUSTUP_TOOLCHAIN=1.100.1 python web/play/cores/build.py
```

It stops if Rust has another version, and compares the result with the checksum above. All builds so
far, in different folders, gave the same bytes. Another system may give a file that differs but plays the same: then
the script says so and ends with an error, and `--any` lets another version of Rust try.
