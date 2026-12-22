//! Dense and sparse transient MNA integration. SciPy supplies packed LAPACK LU and zero-based pivots.
use std::slice::{from_raw_parts, from_raw_parts_mut};

fn dot(a: &[f64], b: &[f64]) -> f64 {
    // Independent products allow SIMD without reordering the reduction.
    let mut sum = 0.0;
    let mut left = a.chunks_exact(4);
    let mut right = b.chunks_exact(4);
    for (x, y) in left.by_ref().zip(right.by_ref()) {
        let products = [x[0] * y[0], x[1] * y[1], x[2] * y[2], x[3] * y[3]];
        for product in products {
            sum += product;
        }
    }
    for (x, y) in left.remainder().iter().zip(right.remainder()) {
        sum += x * y;
    }
    sum
}

fn solve(lu: &[f64], pivots: &[i32], x: &mut [f64]) {
    let n = x.len();
    for (i, &p) in pivots.iter().enumerate() {
        x.swap(i, p as usize);
    }
    for (i, row) in lu.chunks_exact(n).enumerate() {
        let correction = dot(&row[..i], &x[..i]);
        x[i] -= correction;
    }
    for (i, row) in lu.chunks_exact(n).enumerate().rev() {
        x[i] = (x[i] - dot(&row[i + 1..], &x[i + 1..])) / row[i];
    }
}

// Compress once per run. Keep the LAPACK order, including pivot swaps.
struct Rows {
    offsets: Vec<usize>,
    entries: Vec<(usize, f64)>,
}

impl Rows {
    fn new(matrix: &[f64], n: usize, columns: impl Fn(usize) -> std::ops::Range<usize>) -> Self {
        let mut offsets = vec![0];
        let mut entries = Vec::new();
        for (i, row) in matrix.chunks_exact(n).enumerate() {
            for j in columns(i) {
                if row[j] != 0.0 {
                    entries.push((j, row[j]));
                }
            }
            offsets.push(entries.len());
        }
        Self { offsets, entries }
    }

    fn apply(&self, i: usize, x: &[f64]) -> f64 {
        self.entries[self.offsets[i]..self.offsets[i + 1]]
            .iter()
            .map(|&(j, v)| v * x[j])
            .sum()
    }
}

struct Sparse {
    g: Rows,
    c: Rows,

    lower: Rows,
    upper: Rows,
}

impl Sparse {
    fn solve(&self, lu: &[f64], pivots: &[i32], x: &mut [f64]) {
        let n = x.len();
        for (i, &p) in pivots.iter().enumerate() {
            x.swap(i, p as usize);
        }
        for i in 0..n {
            x[i] -= self.lower.apply(i, x);
        }
        for i in (0..n).rev() {
            x[i] = (x[i] - self.upper.apply(i, x)) / lu[i * n + i];
        }
    }
}

/// # Safety
/// Caller owns contiguous row-major buffers: four n*n matrices, n pivots and
/// sources, samples*n states and rates seeded at the first row.
/// Outputs must be exclusive. Pivots must be valid row indices.
#[no_mangle]
pub unsafe extern "C" fn integrate_v3(
    n: usize,
    samples: usize,
    dt: f64,
    trapezoidal: bool,
    g: *const f64,
    c: *const f64,
    history: *const f64,
    lu: *const f64,
    pivots: *const i32,
    source: *const f64,
    states: *mut f64,
    rates: *mut f64,
    cancelled: extern "C" fn() -> bool,
) {
    let (g, c, _h, lu, pivots, b, states, rates) = unsafe {
        (
            from_raw_parts(g, n * n),
            from_raw_parts(c, n * n),
            from_raw_parts(history, n * n),
            from_raw_parts(lu, n * n),
            from_raw_parts(pivots, n),
            from_raw_parts(source, n),
            from_raw_parts_mut(states, samples * n),
            from_raw_parts_mut(rates, samples * n),
        )
    };
    let sparse = (n >= 16
        && samples >= 64
        && lu.iter().filter(|&&v| v != 0.0).count() <= n * n / 2)
        .then(|| Sparse {
            g: Rows::new(g, n, |_| 0..n),
            c: Rows::new(c, n, |_| 0..n),

            lower: Rows::new(lu, n, |i| 0..i),
            upper: Rows::new(lu, n, |i| i + 1..n),
        });

    for step in 1..samples {
        if step % 128 == 0 && cancelled() {
            return;
        }
        let (past, future) = states.split_at_mut(step * n);
        let prev = &past[past.len() - n..];
        let x = &mut future[..n];
        let (past_rate, next_rate) = rates.split_at_mut(step * n);
        let last = &past_rate[past_rate.len() - n..];
        for i in 0..n {
            let row = i * n..(i + 1) * n;
            let (gx, cr) = if let Some(s) = &sparse {
                (s.g.apply(i, prev), s.c.apply(i, last))
            } else {
                (dot(&g[row.clone()], prev), dot(&c[row], last))
            };
            x[i] = b[i] - gx + if trapezoidal { cr } else { 0. };
        }
        if let Some(s) = &sparse {
            s.solve(lu, pivots, x);
        } else {
            solve(lu, pivots, x);
        }
        for i in 0..n {
            next_rate[i] = if trapezoidal {
                (2. / dt) * x[i] - last[i]
            } else {
                x[i] / dt
            };
            x[i] += prev[i];
        }
    }
}

mod adaptive;

/// # Safety
/// Packed CSR has 5*n rows (history, G, C, strict L, strict U) with valid
/// zero-based column indices. Permutations are SuperLU's original-to-factor
/// maps. Output slices are exclusive and hold samples*n states and rates.
#[no_mangle]
pub unsafe extern "C" fn sparse_v2(
    n: usize,
    samples: usize,
    dt: f64,
    trap: bool,
    offsets: *const i32,
    cols: *const i32,
    data: *const f64,
    rows: *const i32,
    columns: *const i32,
    diag: *const f64,
    b: *const f64,
    state: *mut f64,
    rates: *mut f64,
    cancelled: extern "C" fn() -> bool,
) {
    let offsets = unsafe { from_raw_parts(offsets, 5 * n + 1) };
    let nnz = offsets[5 * n] as usize;
    let (cols, data, rows, columns, diag, b, state, rates) = unsafe {
        (
            from_raw_parts(cols, nnz),
            from_raw_parts(data, nnz),
            from_raw_parts(rows, n),
            from_raw_parts(columns, n),
            from_raw_parts(diag, n),
            from_raw_parts(b, n),
            from_raw_parts_mut(state, samples * n),
            from_raw_parts_mut(rates, samples * n),
        )
    };
    let apply = |i: usize, x: &[f64]| -> f64 {
        (offsets[i] as usize..offsets[i + 1] as usize)
            .map(|j| data[j] * x[cols[j] as usize])
            .sum()
    };
    let mut work = vec![0.; n];

    for step in 1..samples {
        if step % 32 == 0 && cancelled() {
            return;
        }
        let (past, next) = state.split_at_mut(step * n);
        let prev = &past[past.len() - n..];
        let x = &mut next[..n];
        let (past_rate, next_rate) = rates.split_at_mut(step * n);
        let last = &past_rate[past_rate.len() - n..];
        for i in 0..n {
            work[rows[i] as usize] =
                b[i] - apply(n + i, prev) + if trap { apply(2 * n + i, last) } else { 0. };
        }
        for i in 0..n {
            work[i] -= apply(3 * n + i, &work);
        }
        for i in (0..n).rev() {
            work[i] = (work[i] - apply(4 * n + i, &work)) / diag[i];
        }
        for i in 0..n {
            let change = work[columns[i] as usize];
            x[i] = prev[i] + change;
            next_rate[i] = if trap {
                (2. / dt) * change - last[i]
            } else {
                change / dt
            };
        }
    }
}
