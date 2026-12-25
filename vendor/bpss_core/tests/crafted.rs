//! Damaged and hostile files (SR-92, ported from Writer's SR-33): each must fail with an error,
//! or open within limits, and never take the process down (a stack overflow or a failed
//! allocation aborts it). Part names are a presentation's.
use bpss_core::package::{Package, PkgError, MAX_ENTRIES, MAX_PART};
use bpss_core::xml::{XmlDoc, MAX_DEPTH};
use std::io::Write;

/// Slides' blank template.
fn template() -> Vec<u8> {
    std::fs::read(format!("{}/../../share/templates/Blank.pptx", env!("CARGO_MANIFEST_DIR"))).unwrap()
}

/// The blank template with `inner` placed inside the first slide master's shape tree.
fn with_master_shapes(inner: &str) -> (Vec<u8>, String) {
    let mut pkg = Package::open(&template()).unwrap();
    let part = pkg
        .part_names()
        .into_iter()
        .filter(|n| n.starts_with("ppt/slideMasters/") && n.ends_with(".xml"))
        .min()
        .expect("a slide master");
    let doc = String::from_utf8(pkg.raw(&part).unwrap().to_vec()).unwrap();
    let at = doc.find("</p:spTree>").expect("a shape tree");
    let new = format!("{}{}{}", &doc[..at], inner, &doc[at..]);
    pkg.put_raw(&part, new.into_bytes());
    (pkg.write().unwrap(), part)
}

/// Runs `f` on a thread with the stack the app's main thread has (8 MiB), so a test passing
/// here means the app would not overflow either.
fn on_app_stack<F: FnOnce() + Send + 'static>(f: F) {
    std::thread::Builder::new().stack_size(8 << 20).spawn(f).unwrap().join().unwrap();
}

#[test]
fn elements_nested_too_deep_are_an_error() {
    let n = 200_000;
    let xml = format!("{}{}", "<a>".repeat(n), "</a>".repeat(n));
    let e = XmlDoc::parse(xml.as_bytes()).err().expect("refused");
    assert!(e.0.contains("nested"), "{}", e.0);
    // one past the limit is refused, the limit itself is not
    let at = |k: usize| format!("{}{}", "<a>".repeat(k), "</a>".repeat(k));
    assert!(XmlDoc::parse(at(MAX_DEPTH).as_bytes()).is_ok());
    assert!(XmlDoc::parse(at(MAX_DEPTH + 1).as_bytes()).is_err());
    // inside a presentation part: the part does not load
    let (z, part) = with_master_shapes(&format!("{}{}", "<p:grpSp>".repeat(n / 2), "</p:grpSp>".repeat(n / 2)));
    let mut pkg = Package::open(&z).unwrap();
    match pkg.xml(&part) {
        Err(PkgError::Xml(e)) => assert!(e.0.contains("nested"), "{}", e.0),
        Err(e) => panic!("wrong error: {e}"),
        Ok(_) => panic!("a part nested that deep loaded"),
    }
}

#[test]
fn nesting_just_inside_the_limit_loads_copies_and_saves() {
    on_app_stack(|| {
        // groups inside groups, up to the limit (the master's root, cSld and spTree are 3 deep)
        let k = MAX_DEPTH - 8;
        let (z, part) = with_master_shapes(&format!("{}<p:sp/>{}", "<p:grpSp>".repeat(k), "</p:grpSp>".repeat(k)));
        let mut pkg = Package::open(&z).unwrap();
        let text = pkg.xml(&part).unwrap().serialize();
        let again = XmlDoc::parse(text.as_bytes()).unwrap();
        assert_eq!(again.serialize(), text);
        let _copy = pkg.xml(&part).unwrap().clone();
        pkg.xml_mut(&part).unwrap();
        let out = pkg.write().unwrap();
        let mut back = Package::open(&out).unwrap();
        assert!(back.xml(&part).is_ok());
    });
}

fn zip_of(entries: &[(&str, &[u8])]) -> Vec<u8> {
    let mut buf = Vec::new();
    {
        let mut w = zip::ZipWriter::new(std::io::Cursor::new(&mut buf));
        let o = zip::write::SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
        for (n, b) in entries {
            w.start_file(*n, o).unwrap();
            w.write_all(b).unwrap();
        }
        w.finish().unwrap();
    }
    buf
}

#[test]
fn a_part_that_unpacks_past_the_limit_is_an_error() {
    // compresses to about half a megabyte
    let big = vec![b'x'; (MAX_PART + 1) as usize];
    let z = zip_of(&[("[Content_Types].xml", b"<Types/>"), ("ppt/media/big.bin", &big)]);
    drop(big);
    assert!(z.len() < 4 << 20);
    match Package::open(&z) {
        Err(PkgError::TooLarge(p)) => assert_eq!(p, "ppt/media/big.bin"),
        Err(e) => panic!("wrong error: {e}"),
        Ok(_) => panic!("opened"),
    }
}

#[test]
fn parts_that_together_unpack_past_the_package_limit_are_an_error() {
    // three parts of 400 MB each: each within the part limit, together past 1 GB
    let big = vec![b'z'; 400 << 20];
    let z = zip_of(&[
        ("[Content_Types].xml", b"<Types/>"),
        ("ppt/media/media1.bin", &big),
        ("ppt/media/media2.bin", &big),
        ("ppt/media/media3.bin", &big),
    ]);
    drop(big);
    match Package::open(&z) {
        Err(PkgError::TooLarge(p)) => assert_eq!(p, "ppt/media/media3.bin"),
        Err(e) => panic!("wrong error: {e}"),
        Ok(_) => panic!("opened"),
    }
}

/// Rewrite the uncompressed sizes in the local header and the central directory of the
/// entry named `name`.
fn lie_about_size(z: &mut [u8], name: &str, size: u32) {
    let nb = name.as_bytes();
    let mut i = 0;
    while i + 46 < z.len() {
        if z[i..i + 4] == [0x50, 0x4b, 0x03, 0x04] && z.get(i + 30..i + 30 + nb.len()) == Some(nb) {
            z[i + 22..i + 26].copy_from_slice(&size.to_le_bytes());
        }
        if z[i..i + 4] == [0x50, 0x4b, 0x01, 0x02] && z.get(i + 46..i + 46 + nb.len()) == Some(nb) {
            z[i + 24..i + 28].copy_from_slice(&size.to_le_bytes());
        }
        i += 1;
    }
}

#[test]
fn a_part_that_unpacks_past_what_it_declares_is_still_stopped() {
    let big = vec![b'y'; (MAX_PART + 4096) as usize];
    let mut z = zip_of(&[("[Content_Types].xml", b"<Types/>"), ("ppt/media/liar.bin", &big)]);
    drop(big);
    lie_about_size(&mut z, "ppt/media/liar.bin", 100);
    // the zip reader may notice the size mismatch itself; either way it is an error, and no
    // more than the limit is ever unpacked
    assert!(Package::open(&z).is_err(), "opened");
}

#[test]
fn a_declared_size_far_past_the_limit_is_refused_before_reading() {
    let mut z = zip_of(&[("[Content_Types].xml", b"<Types/>"), ("ppt/media/small.bin", b"tiny")]);
    lie_about_size(&mut z, "ppt/media/small.bin", u32::MAX);
    assert!(matches!(Package::open(&z), Err(PkgError::TooLarge(_))));
}

#[test]
fn too_many_parts_is_an_error() {
    // empty stored entries: about 100 bytes each in the file
    let mut buf = Vec::new();
    {
        let mut w = zip::ZipWriter::new(std::io::Cursor::new(&mut buf));
        let o = zip::write::SimpleFileOptions::default().compression_method(zip::CompressionMethod::Stored);
        for i in 0..=MAX_ENTRIES {
            w.start_file(format!("ppt/media/m{i}.bin"), o).unwrap();
        }
        w.finish().unwrap();
    }
    match Package::open(&buf) {
        Err(PkgError::Zip(m)) => assert!(m.contains("parts in one package"), "{m}"),
        Err(e) => panic!("wrong error: {e}"),
        Ok(_) => panic!("opened"),
    }
}

#[test]
fn the_too_large_error_names_the_part() {
    let m = PkgError::TooLarge("ppt/media/big.bin".into()).to_string();
    assert!(m.contains("ppt/media/big.bin") && m.contains("512 MB") && m.contains("1024 MB"), "{m}");
}

/// An EMF with one StretchDIBits record whose 8-bit DIB claims `used` palette colours.
fn emf_with_palette(used: u32) -> Vec<u8> {
    let mut b = vec![0u8; 88];
    b[0..4].copy_from_slice(&1u32.to_le_bytes());
    b[4..8].copy_from_slice(&88u32.to_le_bytes());
    b[32..36].copy_from_slice(&100i32.to_le_bytes());
    b[36..40].copy_from_slice(&100i32.to_le_bytes());
    b[40..44].copy_from_slice(b" EMF");
    // StretchDIBits: 80 bytes of fields, then the BITMAPINFOHEADER, a 4-colour table, the pixels
    let mut r = vec![0u8; 80];
    r[0..4].copy_from_slice(&81u32.to_le_bytes());
    let (off_bmi, off_bits) = (80u32, 80u32 + 40 + 16);
    r[48..52].copy_from_slice(&off_bmi.to_le_bytes());
    r[52..56].copy_from_slice(&56u32.to_le_bytes());
    r[56..60].copy_from_slice(&off_bits.to_le_bytes());
    r[60..64].copy_from_slice(&4u32.to_le_bytes());
    r[40..44].copy_from_slice(&1i32.to_le_bytes());
    r[44..48].copy_from_slice(&1i32.to_le_bytes());
    r[72..76].copy_from_slice(&10i32.to_le_bytes());
    r[76..80].copy_from_slice(&10i32.to_le_bytes());
    let mut h = vec![0u8; 40];
    h[0..4].copy_from_slice(&40u32.to_le_bytes());
    h[4..8].copy_from_slice(&1i32.to_le_bytes());
    h[8..12].copy_from_slice(&1i32.to_le_bytes());
    h[12..14].copy_from_slice(&1u16.to_le_bytes());
    h[14..16].copy_from_slice(&8u16.to_le_bytes());
    h[32..36].copy_from_slice(&used.to_le_bytes());
    r.extend(h);
    r.extend([0u8; 16]);
    r.extend([0u8; 4]);
    let len = r.len() as u32;
    r[4..8].copy_from_slice(&len.to_le_bytes());
    b.extend(r);
    let mut eof = vec![0u8; 20];
    eof[0..4].copy_from_slice(&14u32.to_le_bytes());
    eof[4..8].copy_from_slice(&20u32.to_le_bytes());
    b.extend(eof);
    b
}

#[test]
fn a_metafile_picture_claiming_billions_of_colours_draws_without_them() {
    let surf = cairo::ImageSurface::create(cairo::Format::ARgb32, 50, 50).unwrap();
    let cr = cairo::Context::new(&surf).unwrap();
    // a sane one first: the record is read at all
    assert!(bpss_core::metafile::draw(&emf_with_palette(4), &cr, 50.0, 50.0));
    assert!(bpss_core::metafile::draw(&emf_with_palette(u32::MAX), &cr, 50.0, 50.0));
}

/// An EMF that creates a pen at object index 2^32-1.
#[test]
fn a_metafile_object_index_past_the_table_is_ignored() {
    let mut b = emf_with_palette(4);
    b.truncate(88);
    let mut r = vec![0u8; 28];
    r[0..4].copy_from_slice(&38u32.to_le_bytes()); // CreatePen
    r[4..8].copy_from_slice(&28u32.to_le_bytes());
    r[8..12].copy_from_slice(&u32::MAX.to_le_bytes());
    b.extend(r);
    let mut eof = vec![0u8; 20];
    eof[0..4].copy_from_slice(&14u32.to_le_bytes());
    eof[4..8].copy_from_slice(&20u32.to_le_bytes());
    b.extend(eof);
    let surf = cairo::ImageSurface::create(cairo::Format::ARgb32, 50, 50).unwrap();
    let cr = cairo::Context::new(&surf).unwrap();
    assert!(bpss_core::metafile::draw(&b, &cr, 50.0, 50.0));
}
