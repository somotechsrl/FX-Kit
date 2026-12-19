//! Embeds the FX-Kit icon in the Windows launcher, so that its shortcuts,
//! the installed-apps list and the taskbar show FX-Kit rather than a
//! generic program icon.
use std::{env, fs, path::PathBuf, process::Command};

fn main() {
    let icon = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap())
        .join("../../assets/icons/fx-kit.ico");
    println!("cargo:rerun-if-changed={}", icon.display());
    println!("cargo:rerun-if-env-changed=WINDRES");
    if env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows")
        || env::var_os("CARGO_FEATURE_WINDOWS_LAUNCHER").is_none()
    {
        return;
    }
    assert_eq!(
        env::var("CARGO_CFG_TARGET_ENV").as_deref(),
        Ok("gnu"),
        "Il lanciatore Windows si costruisce con la toolchain GNU"
    );
    let out = PathBuf::from(env::var("OUT_DIR").unwrap());
    let icon = icon.canonicalize().expect("Icona FX-Kit mancante");
    let script = out.join("launcher.rc");
    fs::write(
        &script,
        format!(
            "1 ICON \"{}\"\n",
            icon.display().to_string().replace('\\', "/")
        ),
    )
    .unwrap();
    let object = out.join("launcher-icon.o");
    let windres = env::var("WINDRES").unwrap_or_else(|_| {
        let arch = env::var("CARGO_CFG_TARGET_ARCH").unwrap();
        format!("{arch}-w64-mingw32-windres")
    });
    let status = Command::new(&windres)
        .args(["-O", "coff", "-i"])
        .arg(&script)
        .arg("-o")
        .arg(&object)
        .status()
        .unwrap_or_else(|error| panic!("{windres} non disponibile: {error}"));
    assert!(status.success(), "{windres} non riuscito");
    println!(
        "cargo:rustc-link-arg-bin=fx-kit-launcher={}",
        object.display()
    );
}
