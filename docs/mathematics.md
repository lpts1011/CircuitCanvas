# Mathematical Model and Verification

## Modified Nodal Analysis

CircuitCanvas uses Modified Nodal Analysis (MNA) to turn a circuit graph into

\[
Gx(t)+C\dot{x}(t)=b(t).
\]

The ground node is the battery's negative terminal. The unknown vector contains every other node voltage, the battery current, and one auxiliary current for each inductor.

## Component stamps

For a two-terminal component between nodes \(a\) and \(b\), define

\[
S(a,b,y)=
\begin{bmatrix}
+y & -y\\
-y & +y
\end{bmatrix}.
\]

- A resistor contributes \(S(a,b,1/R)\) to \(G\).
- A capacitor contributes \(S(a,b,C)\) to the dynamic matrix \(C\).
- An ideal voltage source adds an incidence row and column to \(G\), with its voltage in \(b\).
- An inductor adds an incidence row and column to \(G\) and \(-L\) on its auxiliary-current diagonal in the dynamic matrix.
- A lamp is a resistor: \(S(a,b,1/R)\). Its brightness on screen is \(\min(1, \sqrt{P/12\,\text{W}})\).
- An extra battery is another ideal voltage source, terminal \(a\) its + end. It switches on at \(t = 0\) with the main battery.
- An ideal ammeter, and a closed switch, are 0 V sources: an incidence row and column with \(0\) in \(b\). The auxiliary unknown is exactly the current through it, and it adds no resistance.
- An ideal voltmeter, and an open switch, contribute nothing: no current flows through them. The voltmeter's reading is \(v_a - v_b\); a node reached only through such parts is left out of the system (its voltage reads as 0).

An ammeter or closed switch whose ends a wire already joins is bypassed and left out, since a 0 V source from a node to itself would make the system singular. A loop made only of batteries, ammeters and closed switches has no single solution (an ammeter across a battery is a short circuit; two ideal batteries side by side fight), so the circuit is rejected with a message naming the parts in the loop.

Every reading uses the passive sign convention: voltage is \(v_a - v_b\) and current is positive from \(a\) through the part to \(b\), shown on screen by the + / − marks and the arrow on the lead at \(a\). A battery that supplies energy therefore has a negative current and power.

Ground-node rows and columns are omitted rather than inserted as zero equations.

## Kirchhoff equations shown in the UI

For every non-reference node, CircuitCanvas reports KCL using signed branch currents:

\[
\sum_{e\in\delta(n)} s_{n,e} i_e(t)=0.
\]

It builds a fundamental cycle basis on the component multigraph and reports one independent KVL equation per cycle:

\[
\sum_{e\in\mathcal{C}} s_{\mathcal{C},e} v_e(t)=0.
\]

Parallel edges are preserved, so a two-edge loop is represented correctly. Every equation shows its symbolic form, signed numeric substitution at the selected time, and the computed residual. The differential view prints the R/C/L constitutive equations and the exact MNA descriptor matrices.

## Time integration

The battery is treated as a step from 0 V to the configured value. With a fixed step \(\Delta t\), the implicit trapezoidal update is

\[
\left(G+\frac{2C}{\Delta t}\right)x_{k+1}
=\left(\frac{2C}{\Delta t}-G\right)x_k+b_{k+1}+b_k.
\]

The left-hand matrix remains constant for a linear circuit and fixed time step, so its LU factorization is reused. Backward Euler is available through

\[
\left(G+\frac{C}{\Delta t}\right)x_{k+1}
=\frac{C}{\Delta t}x_k+b_{k+1}.
\]

To keep every displayed residual faithful to the discrete solve, ordinary equations for the trapezoidal method use algebraic voltages and currents at the interval midpoint and reactive derivatives across that interval. Backward Euler uses the right endpoint. The initial sample represents the unenergized state immediately before the source step. With these conventions, KCL, KVL, element-law, and animated wire-flow residuals all test the same numerical equation.

## Automatic time span

With **Auto** enabled, the span is chosen from the circuit's natural frequencies, the
finite generalized eigenvalues λ of

\[
G v = -\lambda C v .
\]

Each mode decays like \(e^{\operatorname{Re}(\lambda) t}\), so the slowest time constant is
\(\tau = 1 / \min |\operatorname{Re}\lambda|\). The simulated span is \(5\tau\), after which
less than 1 % of the step response remains, rounded up to 1, 2, 2.5, or 5 × 10ⁿ seconds.
Lossless oscillations (purely imaginary λ) never settle, so the span then covers five periods
\(2\pi / |\operatorname{Im}\lambda|\). A purely resistive circuit has no finite λ and keeps the
configured span.

A lightly damped circuit can ring for far longer than the 1000 samples of a run can
resolve. Then the span is shortened to at most \(T_{\min} \cdot 999 / 25\), where
\(T_{\min} = 2\pi / \max |\operatorname{Im}\lambda|\) is the fastest period, so every period
still gets about 25 samples (but never below five such periods). The response has then
not settled at the end of the span: the last sample is the state *at the end of the span*,
not the steady state. Type a longer span to watch the oscillation die away.

## Reported quantities

Voltage is defined from each component's `node_a` to `node_b`. Current follows the same passive reference direction.

\[
i_R=\frac{v_R}{R},\qquad
i_C=C\frac{dv_C}{dt},\qquad
v_L=L\frac{di_L}{dt}.
\]

Instantaneous passive power is

\[
p(t)=v(t)i(t).
\]

Reactive stored energy is

\[
E_C=\frac{1}{2}Cv_C^2,\qquad
E_L=\frac{1}{2}Li_L^2.
\]

The source current uses the MNA auxiliary-current direction. A negative source power means the battery is delivering energy to the network; the user-facing summary reports delivered magnitude.

## Current arrows on ideal wires

MNA solves branch currents through physical elements, not an arbitrary current for every zero-resistance drawing segment. CircuitCanvas converts those solved terminal currents into wire arrows by solving

\[
Bf=-q,
\]

where `B` is the oriented incidence matrix of each connected wire network, `q` is the vector of solved terminal injections, and `f` contains displayed wire currents. The least-norm solution is deterministic and satisfies KCL at every junction. Its residual is tested independently.

The arrow direction follows the sign of `f`; speed increases logarithmically with magnitude and arrows stop when the current is numerically zero or the simulation result is stale. In a closed loop made only of ideal wire, several segment-current assignments are physically equivalent, so the least-norm result is a visualization convention rather than an extra physical claim.

## Analytical verification

The automated suite compares simulated curves with closed forms.

For RC charging:

\[
v_C(t)=V\left(1-e^{-t/(RC)}\right).
\]

For an RL step:

\[
i_L(t)=\frac{V}{R}\left(1-e^{-Rt/L}\right).
\]

Additional fixtures cover resistor-only DC behavior, underdamped RLC response, backward Euler, finite results, matrix residuals, KCL/KVL consistency, and reactive energy.

Numerical tolerances scale with the selected step size. The tests deliberately compare physical behavior rather than implementation details.
