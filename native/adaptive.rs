//! Step doubling for small, nonsingular linear networks.
use super::{dot, solve};
use std::slice::{from_raw_parts, from_raw_parts_mut};

struct Factor {
    lu: Vec<f64>,
    pivots: Vec<i32>,
    history: Vec<f64>,
}

impl Factor {
    fn new(g: &[f64], c: &[f64], n: usize, h: f64, trap: bool) -> Option<Self> {
        let mut lu = Vec::with_capacity(n * n);
        let mut history = Vec::with_capacity(n * n);
        for (&a, &b) in g.iter().zip(c) {
            let v = if trap { 2. * b / h } else { b / h };
            lu.push(a + v);
            history.push(if trap { v - a } else { v });
        }
        let mut pivots = Vec::with_capacity(n);
        for j in 0..n {
            let mut p = j;
            for i in j + 1..n {
                if lu[i * n + j].abs() > lu[p * n + j].abs() {
                    p = i;
                }
            }
            if lu[p * n + j] == 0. || !lu[p * n + j].is_finite() {
                return None;
            }
            pivots.push(p as i32);
            if p != j {
                for k in 0..n {
                    lu.swap(p * n + k, j * n + k);
                }
            }
            for i in j + 1..n {
                lu[i * n + j] /= lu[j * n + j];
                for k in j + 1..n {
                    lu[i * n + k] -= lu[i * n + j] * lu[j * n + k];
                }
            }
        }
        Some(Self {
            lu,
            pivots,
            history,
        })
    }

    fn advance(&self, x: &[f64], b: &[f64], twice: bool, y: &mut [f64]) {
        for (i, row) in self.history.chunks_exact(x.len()).enumerate() {
            y[i] = dot(row, x) + b[i];
            if twice {
                y[i] += b[i];
            }
        }
        solve(&self.lu, &self.pivots, y);
    }
}

/// # Safety
/// Inputs are contiguous n*n G,C and n source entries. Output buffers are
/// exclusive with capacity rows of time, state (width n) and residual.
/// Returns the used row count or zero to retry through the reference path.
#[no_mangle]
pub unsafe extern "C" fn adaptive_v1(
    n: usize,
    capacity: usize,
    end: f64,
    initial: f64,
    trap: bool,
    g: *const f64,
    c: *const f64,
    b: *const f64,
    time: *mut f64,
    state: *mut f64,
    residual: *mut f64,
    cancelled: extern "C" fn() -> bool,
) -> usize {
    let (g, c, b, time, state, residual) = unsafe {
        (
            from_raw_parts(g, n * n),
            from_raw_parts(c, n * n),
            from_raw_parts(b, n),
            from_raw_parts_mut(time, capacity),
            from_raw_parts_mut(state, capacity * n),
            from_raw_parts_mut(residual, capacity),
        )
    };
    time[0] = 0.;
    residual[0] = 0.;
    state[..n].fill(0.);
    let mut count = 1;
    let mut h = initial;
    let mut peak = vec![0.0_f64; n];
    let mut coarse = vec![0.; n];
    let mut mid = vec![0.; n];
    let mut fine = vec![0.; n];
    let mut v = vec![0.; n];
    let mut deriv = vec![0.; n];
    let mut factors: Option<(f64, Factor, Factor)> = None;
    for trial in 0..50000 {
        if count + 2 > capacity || (trial % 32 == 0 && cancelled()) {
            return 0;
        }
        let t = time[count - 1];
        if h >= (end - t) * (1. - 1e-14) {
            h = end - t;
        }
        let half = h * 0.5;
        if !(t < t + half && t + half < t + h) {
            return 0;
        }
        if factors.as_ref().map(|f| f.0) != Some(h) {
            let Some(full) = Factor::new(g, c, n, h, trap) else {
                return 0;
            };
            let Some(split) = Factor::new(g, c, n, half, trap) else {
                return 0;
            };
            factors = Some((h, full, split));
        }
        let Some((_, full, split)) = &factors else {
            return 0;
        };
        let x = &state[(count - 1) * n..count * n];
        full.advance(x, b, trap && t > 0., &mut coarse);
        split.advance(x, b, trap && t > 0., &mut mid);
        split.advance(&mid, b, trap, &mut fine);
        let mut error = 0.0_f64;
        for i in 0..n {
            if t == 0. {
                peak[i] = peak[i].max(fine[i].abs());
            }
            let e = (fine[i] - coarse[i]).abs() / (1e-10 + 1e-5 * peak[i].max(fine[i].abs()));
            if !e.is_finite() {
                return 0;
            }
            error = error.max(e);
        }
        if error > 1. {
            h = half;
            continue;
        }
        let last = if h == end - t { end } else { t + h };
        for (moment, y) in [(t + half, &mid), (last, &fine)] {
            let prev = &state[(count - 1) * n..count * n];
            for i in 0..n {
                v[i] = if trap { (prev[i] + y[i]) * 0.5 } else { y[i] };
                deriv[i] = (y[i] - prev[i]) / (moment - time[count - 1]);
                peak[i] = peak[i].max(y[i].abs());
            }
            let scale = if trap && count == 1 { 0.5 } else { 1. };
            let mut norm = 0.0_f64;
            for i in 0..n {
                let row = i * n..(i + 1) * n;
                let r = dot(&g[row.clone()], &v) + dot(&c[row], &deriv) - scale * b[i];
                if !r.is_finite() {
                    return 0;
                }
                norm = norm.max(r.abs());
            }
            time[count] = moment;
            state[count * n..(count + 1) * n].copy_from_slice(y);
            residual[count] = norm;
            count += 1;
        }
        if last >= end {
            return count;
        }
        if error < 0.1 {
            h *= 2.;
        }
    }
    0
}
