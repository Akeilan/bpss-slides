//! Hostile presentations (SR-92): groups nested as deep as the XML limit allows open, draw and
//! save on the app's main-thread stack; deeper ones fail with an error instead of crashing.
use bpss_core::package::Package;
use bpss_core::xml::MAX_DEPTH;
use slides_core::model::Deck;
use slides_core::render::{Opts, Painter};

fn template() -> Vec<u8> {
    std::fs::read(format!("{}/../share/templates/Blank.pptx", env!("CARGO_MANIFEST_DIR"))).unwrap()
}

/// The blank template with `inner` placed inside slide 1's shape tree.
fn with_slide_shapes(inner: &str) -> Vec<u8> {
    let mut pkg = Package::open(&template()).unwrap();
    let part = "ppt/slides/slide1.xml";
    let doc = String::from_utf8(pkg.raw(part).unwrap().to_vec()).unwrap();
    let at = doc.find("</p:spTree>").expect("a shape tree");
    pkg.put_raw(part, format!("{}{}{}", &doc[..at], inner, &doc[at..]).into_bytes());
    pkg.write().unwrap()
}

/// A group holding a group ... `k` deep, with a filled rectangle with text at the bottom.
fn nested_groups(k: usize) -> String {
    let open = r#"<p:grpSp><p:nvGrpSpPr><p:cNvPr id="9" name="G"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>"#;
    let leaf = r#"<p:sp><p:nvSpPr><p:cNvPr id="10" name="R"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:solidFill><a:srgbClr val="FF0000"/></a:solidFill></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>deep</a:t></a:r></a:p></p:txBody></p:sp>"#;
    format!("{}{}{}", open.repeat(k), leaf, "</p:grpSp>".repeat(k))
}

fn draw_all(deck: &mut Deck) {
    let surf = cairo::ImageSurface::create(cairo::Format::ARgb32, 200, 120).unwrap();
    let cr = cairo::Context::new(&surf).unwrap();
    let mut p = Painter::new();
    for part in deck.slides.clone() {
        p.draw(deck, &part, &cr, &Opts { edit: true, ..Default::default() });
        p.draw(deck, &part, &cr, &Opts { edit: false, ..Default::default() });
    }
}

fn on_app_stack<F: FnOnce() + Send + 'static>(f: F) {
    std::thread::Builder::new().stack_size(8 << 20).spawn(f).unwrap().join().unwrap();
}

#[test]
fn groups_nested_just_inside_the_limit_open_draw_and_save() {
    on_app_stack(|| {
        // sld, cSld, spTree, then the leaf shape's own levels (sp, txBody, p, r, t)
        let k = MAX_DEPTH - 10;
        let mut deck = Deck::open(&with_slide_shapes(&nested_groups(k))).unwrap();
        assert_eq!(deck.slides.len(), 1);
        assert!(deck.pkg.xml("ppt/slides/slide1.xml").is_ok(), "the slide's XML loads");
        draw_all(&mut deck);
        let out = deck.bytes().unwrap();
        let mut again = Deck::open(&out).unwrap();
        draw_all(&mut again);
    });
}

#[test]
fn groups_nested_past_the_limit_do_not_crash() {
    on_app_stack(|| {
        let mut deck = match Deck::open(&with_slide_shapes(&nested_groups(100_000))) {
            Ok(d) => d,
            Err(_) => return,
        };
        assert!(deck.pkg.xml("ppt/slides/slide1.xml").is_err(), "the slide's XML is refused");
        // the slide's XML does not load: it draws as nothing and the deck still saves
        draw_all(&mut deck);
        let _ = deck.bytes();
    });
}
