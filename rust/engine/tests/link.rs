//! The link against a site which behaves like IntervalsMaster, failures included.
use fx_kit_engine::link::{Event, Link, Order, outgoing};
use serde_json::{Value, json};
use std::{
    sync::{Arc, Mutex, mpsc},
    time::{Duration, Instant},
};

fn until(link: &mut Link, wanted: impl Fn(&Event) -> bool) -> Vec<Event> {
    let end = Instant::now() + Duration::from_secs(20);
    let mut seen = vec![];
    while Instant::now() < end {
        seen.extend(link.poll());
        if seen.iter().any(&wanted) {
            return seen;
        }
        std::thread::sleep(Duration::from_millis(10));
    }
    panic!("missing event, seen {seen:?}, {:?}", link.view());
}

#[test]
fn a_program_is_linked_hears_and_delivers() {
    let server = tiny_http::Server::http("127.0.0.1:0").unwrap();
    let origin = format!("http://{}", server.server_addr());
    // SAFETY: this test binary has a single test, and no thread runs yet.
    unsafe { std::env::set_var("FX_KIT_INTERVALSMASTER", &origin) };
    let (tell, news) = mpsc::channel::<Value>();
    let taken = Arc::new(Mutex::new(vec![]));
    let gone = Arc::new(Mutex::new(false));
    let (kept, ended) = (taken.clone(), gone.clone());
    std::thread::spawn(move || {
        let mut failures = 2;
        for mut request in server.incoming_requests() {
            let url = request.url().to_owned();
            let bearer = request
                .headers()
                .iter()
                .any(|h| h.field.equiv("Authorization") && h.value.as_str() == "Bearer fx_secret");
            let mut body = vec![];
            request.as_reader().read_to_end(&mut body).unwrap();
            let sent: Value = serde_json::from_slice(&body).unwrap_or_default();
            let (status, reply) = match url.as_str() {
                "/fx-kit/device/pair" if sent["code"] == "ABCD-EFGH" => {
                    (200, json!({"token": "fx_secret"}))
                }
                "/fx-kit/device/pair" => (403, json!({"detail": "no"})),
                _ if !bearer || *ended.lock().unwrap() => (401, json!({})),
                // A network which fails first, then the site as it is.
                "/fx-kit/device/listen" if failures > 0 => {
                    failures -= 1;
                    (502, json!({}))
                }
                "/fx-kit/device/listen" => match sent["after"].as_u64() {
                    Some(0) => (200, json!({"after": 5, "commands": []})),
                    Some(5) => {
                        let orders = json!([{"op": "delete", "import": 7}, {"op": "record", "request": 7},
                            {"op": "send", "import": 7, "loops": [1, 3], "merged": false}]);
                        (200, json!({"after": 6, "commands": orders}))
                    }
                    _ => {
                        std::thread::sleep(Duration::from_millis(50));
                        (200, json!({"after": 6, "commands": []}))
                    }
                },
                "/fx-kit/device/state" => {
                    tell.send(sent).unwrap();
                    (204, json!(null))
                }
                "/fx-kit/device/loop?import=7&loop=3&lowered=185" => {
                    let mut kept = kept.lock().unwrap();
                    kept.push(body);
                    if kept.len() == 1 {
                        (503, json!({}))
                    } else {
                        (200, json!({"number": 3}))
                    }
                }
                "/fx-kit/device/loop?import=6&loop=0&lowered=0" => (410, json!({})),
                "/fx-kit/device/loop?import=8&loop=1&lowered=0" => {
                    (422, json!({"detail": "Troppo lungo"}))
                }
                other => panic!("unexpected {other}"),
            };
            let _ = request.respond(
                tiny_http::Response::from_string(reply.to_string()).with_status_code(status),
            );
        }
    });
    let dir = tempfile::tempdir().unwrap();
    let (config, state) = (dir.path().join("config"), dir.path().join("state"));
    let mut link = Link::new(&config, &state);
    assert!(!link.view().linked && link.pair("  ", None).is_err());
    assert_eq!(link.view().site, origin);
    for bad in ["http://example.com", "ftp://127.0.0.1", "https://"] {
        assert!(link.pair("WRONG", Some(bad)).is_err(), "{bad}");
    }
    assert_eq!(link.view().site, origin);
    link.pair("WRONG", Some(&format!(" {origin}/fx-kit ")))
        .unwrap();
    assert_eq!(link.view().site, origin);
    assert!(link.pair("ABCD-EFGH", None).is_err());
    while link.view().pairing {
        assert!(link.poll().is_empty());
        std::thread::sleep(Duration::from_millis(10));
    }
    assert!(link.view().error.unwrap().starts_with("Codice errato"));
    link.pair(" ABCD-EFGH ", None).unwrap();
    let seen = until(&mut link, |e| matches!(e, Event::Order(_)));
    // Only the listed commands exist: the unknown one is dropped.
    let orders: Vec<_> = seen
        .iter()
        .filter_map(|e| {
            if let Event::Order(o) = e {
                Some(o)
            } else {
                None
            }
        })
        .collect();
    assert_eq!(
        orders,
        [&Order::Send {
            import: 7,
            loops: vec![1, 3],
            merged: false
        }]
    );
    assert!(link.view().online);
    let file = config.join("fx-kit/intervalsmaster.json");
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(
            std::fs::metadata(&file).unwrap().permissions().mode() & 0o777,
            0o600
        );
    }

    // The same state is not repeated; a change is told.
    for tempo in [98, 98, 120] {
        link.tell(|| json!({"tempo": tempo, "waiting": link.view().waiting}));
        std::thread::sleep(Duration::from_millis(900));
    }
    let told: Vec<_> = news
        .try_iter()
        .map(|v| v["tempo"].as_i64().unwrap())
        .collect();
    assert_eq!(told, [98, 120]);

    // A loop left from before leaves at the next start, and again after a failure.
    drop(link);
    let write = |import, number, lowered, text: &str| {
        std::fs::create_dir_all(state.join("daw-outbox")).unwrap();
        std::fs::write(
            outgoing(&state.join("daw-outbox"), import, number, lowered),
            text,
        )
        .unwrap();
    };
    write(7, 3, 1.849, "loop");
    write(6, 0, 0., "late");
    write(8, 1, 0., "long");
    let mut link = Link::new(&config, &state);
    let seen = until(&mut link, |e| matches!(e, Event::Lost(_)));
    // One given up on the site is dropped in silence.
    let lost: Vec<_> = seen
        .iter()
        .filter_map(|e| match e {
            Event::Lost(reason) => Some(reason.as_str()),
            _ => None,
        })
        .collect();
    assert_eq!(lost, ["Loop rifiutato · Troppo lungo"]);
    assert_eq!(*taken.lock().unwrap(), [b"loop".to_vec(), b"loop".to_vec()]);
    assert_eq!(link.view().waiting, 0);

    link.reporter()("Disco pieno".into());
    until(
        &mut link,
        |e| matches!(e, Event::Lost(r) if r == "Disco pieno"),
    );

    // Unlinked from the site: the credential disappears here too.
    *gone.lock().unwrap() = true;
    until(&mut link, |e| matches!(e, Event::Unlinked(Some(_))));
    assert!(!link.view().linked && !file.exists());
}
