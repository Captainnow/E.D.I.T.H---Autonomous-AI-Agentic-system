//! Summary statistics helpers for benchmark per-sample metrics.
//!
//! Mirrors `edith.bench._stats` (`mean`, `p50`, `p95`, `min`, `max`, sample `std`).

/// Summary statistics for a slice of sample measurements.
#[derive(Debug, Clone, PartialEq)]
pub struct SummaryStats {
    pub mean: f64,
    pub p50: f64,
    pub p95: f64,
    pub min: f64,
    pub max: f64,
    pub std: f64,
}

/// Compute the `p`-th percentile (0.0..=1.0) via linear interpolation on a sorted slice.
pub fn percentile_sorted(sorted: &[f64], p: f64) -> f64 {
    assert!(!sorted.is_empty());
    let k = (sorted.len() - 1) as f64 * p;
    let f = k as usize;
    let c = f + 1;
    if c >= sorted.len() {
        return sorted[sorted.len() - 1];
    }
    sorted[f] + (k - f as f64) * (sorted[c] - sorted[f])
}

/// Compute `mean`, `p50`, `p95`, `min`, `max`, and sample `std` for `values`.
/// Returns `None` when `values` is empty.
pub fn compute_stats(values: &[f64]) -> Option<SummaryStats> {
    if values.is_empty() {
        return None;
    }
    let mut sorted = values.to_vec();
    sorted.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));

    let n = sorted.len() as f64;
    let mean = sorted.iter().sum::<f64>() / n;
    let p50 = percentile_sorted(&sorted, 0.50);
    let p95 = percentile_sorted(&sorted, 0.95);
    let min = sorted[0];
    let max = sorted[sorted.len() - 1];
    let std = if sorted.len() > 1 {
        let var = sorted.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / (n - 1.0);
        var.sqrt()
    } else {
        0.0
    };

    Some(SummaryStats {
        mean,
        p50,
        p95,
        min,
        max,
        std,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_compute_stats_empty() {
        assert!(compute_stats(&[]).is_none());
    }

    #[test]
    fn test_compute_stats_single() {
        let s = compute_stats(&[42.0]).unwrap();
        assert_eq!(s.mean, 42.0);
        assert_eq!(s.p50, 42.0);
        assert_eq!(s.p95, 42.0);
        assert_eq!(s.min, 42.0);
        assert_eq!(s.max, 42.0);
        assert_eq!(s.std, 0.0);
    }

    #[test]
    fn test_compute_stats_multiple() {
        let s = compute_stats(&[10.0, 20.0, 30.0, 40.0]).unwrap();
        assert!((s.mean - 25.0).abs() < 1e-9);
        assert!((s.p50 - 25.0).abs() < 1e-9);
        assert!((s.min - 10.0).abs() < 1e-9);
        assert!((s.max - 40.0).abs() < 1e-9);
        // sample stdev of [10, 20, 30, 40] = sqrt(500 / 3)
        assert!((s.std - (500.0_f64 / 3.0).sqrt()).abs() < 1e-9);
    }
}
