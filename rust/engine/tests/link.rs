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
            let ask = json!({"id": 7, "title": "Blues", "track": "Chitarra", "start_bar": 9, "bars": 2,
                "tempo": 120.0, "meter": 4, "count_in": 1, "base": true});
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
                    Some(0) => (200, json!({"after": 5, "commands": [], "request": ask})),
                    Some(5) => {
                        assert_eq!((&sent["request"], &sent["base"]), (&json!(7), &json!(true)));
                        let orders =
                            json!([{"op": "delete", "request": 7}, {"op": "record", "request": 7}]);
                        (200, json!({"after": 6, "commands": orders, "request": ask}))
                    }
                    _ => {
                        std::thread::sleep(Duration::from_millis(50));
                        (200, json!({"after": 6, "commands": [], "request": ask}))
                    }
                },
                "/fx-kit/device/base" => (200, json!("base")),
                "/fx-kit/device/state" => {
                    tell.send(sent).unwrap();
                    (204, json!(null))
                }
                "/fx-kit/device/take?request=7" => {
                    let mut kept = kept.lock().unwrap();
                    kept.push(body);
                    if kept.len() == 1 {
                        (503, json!({}))
                    } else {
                        (200, json!({"number": 4}))
                    }
                }
                "/fx-kit/device/take?request=6" => (410, json!({})),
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
    assert_eq!(orders, [&Order::Record { request: 7 }]);
    let place = |f: fn(&Event) -> bool| seen.iter().position(f).unwrap();
    let (asked, base, order) = (
        place(|e| matches!(e, Event::Request(Some((7, r))) if r.bars == 2)),
        place(|e| matches!(e, Event::Base(7, _))),
        place(|e| matches!(e, Event::Order(_))),
    );
    assert!(asked < base && base < order, "{seen:?}");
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
    for phase in ["ready", "ready", "recording"] {
        link.tell(|| json!({"phase": phase, "waiting": link.view().waiting}));
        std::thread::sleep(Duration::from_millis(900));
    }
    let told: Vec<_> = news
        .try_iter()
        .map(|v| v["phase"].as_str().unwrap().to_owned())
        .collect();
    assert_eq!(told, ["ready", "recording"]);

    // A take left from before leaves at the next start, and again after a failure.
    drop(link);
    let write = |request, take, text: &str| {
        std::fs::create_dir_all(state.join("daw-outbox")).unwrap();
        std::fs::write(outgoing(&state.join("daw-outbox"), request, take), text).unwrap();
    };
    write(7, 0, "take");
    write(6, 0, "late");
    let mut link = Link::new(&config, &state);
    let seen = until(&mut link, |e| matches!(e, Event::Sent { .. }));
    assert!(matches!(
        seen.last(),
        Some(Event::Sent {
            request: 7,
            take: 0,
            number: 4
        })
    ));
    assert!(seen.iter().any(|e| matches!(e, Event::Lost(_))));
    assert_eq!(*taken.lock().unwrap(), [b"take".to_vec(), b"take".to_vec()]);
    assert_eq!(link.view().waiting, 0);

    // Unlinked from the site: the credential disappears here too.
    *gone.lock().unwrap() = true;
    until(&mut link, |e| matches!(e, Event::Unlinked(Some(_))));
    assert!(!link.view().linked && !file.exists());
}
