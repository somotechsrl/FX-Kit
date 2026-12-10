//! One validation and readback policy for all live effect adapters.
use anyhow::{Context, Result, ensure};
use serde_json::Value;
pub fn validate(parameters: &[Value], changes: &Value) -> Result<Vec<(Value, f64)>> {
    let changes = changes
        .as_object()
        .context("Nessuna modifica ai parametri")?;
    ensure!(!changes.is_empty(), "Nessuna modifica ai parametri");
    let mut result = vec![];
    for (id, raw) in changes {
        let p = parameters
            .iter()
            .find(|p| p["id"].as_str() == Some(id))
            .context("Parametro non disponibile")?;
        ensure!(p["readonly"] != true, "Parametro non modificabile");
        let value = raw
            .as_f64()
            .filter(|v| v.is_finite())
            .context("Valore parametro non valido")?;
        if let Some(options) = p["options"].as_array().filter(|v| !v.is_empty()) {
            ensure!(
                options.iter().any(|o| o["value"].as_f64() == Some(value)),
                "Opzione non valida"
            );
        } else {
            ensure!(
                value >= p["min"].as_f64().context("Minimo mancante")?
                    && value <= p["max"].as_f64().context("Massimo mancante")?,
                "Parametro fuori intervallo"
            );
        }
        let step = p["step"].as_f64().unwrap_or(1.);
        let anchor = p["min"].as_f64().unwrap_or(0.);
        ensure!(step.is_finite() && step >= 0., "Passo non valido");
        if step > 0. {
            let steps = (value - anchor) / step;
            ensure!(
                (steps - steps.round()).abs() <= 1e-4,
                "Il parametro non rispetta il passo"
            );
        }
        result.push((p.clone(), value));
    }
    Ok(result)
}
pub fn verify(parameters: &[Value], changes: &Value) -> Result<()> {
    for (id, expected) in changes.as_object().context("Modifiche non valide")? {
        let actual = parameters
            .iter()
            .find(|p| p["id"].as_str() == Some(id))
            .and_then(|p| p["value"].as_f64())
            .context("Parametro non confermato")?;
        ensure!(
            (actual - expected.as_f64().context("Valore non valido")?).abs() <= 0.02,
            "Modifica parametro non confermata"
        );
    }
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn validates_before_writing() {
        let p = vec![json!({"id":"gain","min":-10,"max":10,"step":0.5})];
        assert!(validate(&p, &json!({"gain":1.5})).is_ok());
        for bad in [
            json!({"gain":1.6}),
            json!({"gain":false}),
            json!({"gain":11}),
            json!({"other":1}),
        ] {
            assert!(validate(&p, &bad).is_err());
        }
    }
}
