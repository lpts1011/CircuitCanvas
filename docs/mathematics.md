# Mathematical Model and Verification

## Modified Nodal Analysis

CircuitCanvas uses Modified Nodal Analysis (MNA) to turn a circuit graph into

\[
Gx(t)+C\dot{x}(t)=b(t).
\]

The ground node is the battery's negative terminal. The unknown vector contains every other node voltage, the battery current, and one auxiliary current for each inductor, extra battery, ammeter and closed switch.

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
- An ideal voltmeter, and an open switch, contribute nothing: no current flows through them. The voltmeter's reading is \(v_a - v_b\).

Only the nodes that conducting parts join to the main battery enter the system. A branch joined to it only through voltmeters or open switches carries no current, so it sits at one voltage that the ideal equations leave open; it would make the system singular. CircuitCanvas fills that voltage in after the solve the way real meters settle it: a voltmeter has a very high but finite resistance and an open switch a higher one, so the branch takes the voltage it is joined to through voltmeters (their average, if there are several; failing that, through open switches). A voltmeter across a dead branch therefore reads 0 V, and two voltmeters in series across a battery each read half of it. A branch joined by nothing at all is rejected as floating, as is a second battery cut off from the main one.

An ammeter or closed switch whose ends a wire already joins is bypassed and left out, since a 0 V source from a node to itself would make the system singular. A loop of 0 V parts with a battery in it is a short circuit (an ammeter across a battery, two ideal batteries side by side), so the circuit is rejected with a message naming the parts in the loop. A loop of only ammeters and closed switches, such as two closed switches side by side, fixes the total current through them but not each one's share; the system is then solved by its least-norm solution, which shares the current equally. An ammeter connected across a part (in parallel with it) shorts that part out; the circuit still solves, with a note saying so.

Readings use the passive sign convention: voltage is \(v_a - v_b\) and current is positive from \(a\) through the part to \(b\), shown on screen by the + / − marks and the arrow on the lead at \(a\). Batteries are the exception, so an extra battery reads like the main one: its current is counted out of its + end (the arrow points out of it), and its current and power are positive while it gives energy. In a current law its current therefore enters the + node.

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

Parallel edges are preserved, so a two-edge loop is represented correctly. Every equation shows its symbolic form, signed numeric substitution at the selected time, and the computed residual. The differential view prints each part's constitutive equation and the exact MNA descriptor matrices.

## Time integration

The battery is treated as a step from 0 V to the configured value; the first sample is the unenergized state immediately before it. Every later sample holds the state \(x_k\) and its rate of change \(\dot{x}_k\), which satisfy the circuit equation at that same moment:

\[
Gx_k+C\dot{x}_k=b.
\]

With a fixed step \(\Delta t\), the implicit trapezoidal rule \(x_{k+1}=x_k+\tfrac{\Delta t}{2}(\dot{x}_k+\dot{x}_{k+1})\) turns this into one linear system for the change \(\delta=x_{k+1}-x_k\):

\[
\left(G+\frac{2C}{\Delta t}\right)\delta=b-Gx_k+C\dot{x}_k,
\qquad
\dot{x}_{k+1}=\frac{2\delta}{\Delta t}-\dot{x}_k.
\]

Solving for the change rather than for \(x_{k+1}\) keeps rounding small beside tiny currents. The left-hand matrix remains constant for a linear circuit and fixed time step, so its LU factorization is reused. Backward Euler is available through

\[
\left(G+\frac{C}{\Delta t}\right)\delta=b-Gx_k,
\qquad
\dot{x}_{k+1}=\frac{\delta}{\Delta t}.
\]

Switching the battery on is a jump, and the trapezoidal rule never damps one: a capacitor straight across the battery, or a mode much faster than \(\Delta t\), would make currents swing from sample to sample for the whole run. The first interval is therefore crossed in 16 backward-Euler steps, which do damp it. They grow from \(\Delta t/256\) to \(\Delta t/4\) and shrink again, so that the rates handed to the trapezoidal rule belong to the end of the interval. The charge that reaches a capacitor straight across the battery arrives in no time at all; that infinite spike lies between the first two samples and is not drawn.

Because \(x_k\) and \(\dot{x}_k\) belong to one moment, \(i_C=C\dot{v}_C\) and \(v_L=L\dot{i}_L\) do too. KCL, KVL, element-law, and animated wire-flow residuals all use the values shown on screen, and parts in series show the same current at every sample.

## Switches that flip during the run

A flip divides the run into phases, each with fixed matrices of its own. What passes from one phase to the next is exactly what cannot jump: the charge \(Cv\) on every capacitor and the flux \(Li\) in every inductor. They enter the first step of the new phase as the vector \(Cx\),

\[
\left(G+\frac{C}{h}\right)x=b+\frac{(Cx)_{\text{stored}}}{h},
\]

and the damped steps described above follow, since node voltages and resistor currents may jump. A flip rarely falls on a sample, so the old phase is followed to the exact moment and the new one starts there. A sample at that very moment shows the circuit before the flip. Every phase is validated by itself: a flip that shorts a battery is reported with its time.

A flip can cut a charged capacitor and its resistor off from the battery altogether. They still carry a current, so such a part gets a reference point of its own; its voltages against the main circuit are then settled as for any unpowered branch.

An inductor whose current is left without any path stops at once, with a voltage spike that is infinite in the ideal model and is not drawn. A real switch would spark.

## Automatic time span

With **Auto** enabled, the span is chosen from the circuit's natural frequencies, the
finite generalized eigenvalues λ of

\[
G v = -\lambda C v .
\]

There are as many of them as independent capacitor voltages and inductor currents, counted from
the way the parts are joined: a capacitor that closes a loop of capacitors and batteries adds
none, and neither does an inductor whose current other inductors already fix. Any extra value is
an infinite λ that rounding made finite, and is ignored.

Each mode decays like \(e^{\operatorname{Re}(\lambda) t}\), so the slowest time constant is
\(\tau = 1 / \min |\operatorname{Re}\lambda|\). The simulated span is \(5\tau\), after which
less than 1 % of the step response remains, rounded up to 1, 2, 2.5, or 5 × 10ⁿ seconds.
Lossless oscillations (purely imaginary λ) never settle, so the span then covers five periods
\(2\pi / |\operatorname{Im}\lambda|\). A purely resistive circuit has no finite λ and keeps the
configured span.

With a switch that flips, the span is the time of the last flip plus this estimate for the
circuit it leaves (and at least half as long again as the flip itself).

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

## Final values and worked steps

Long after the battery is connected \(\dot{x}=0\), so the final state solves \(Gx=b\) alone: every capacitor is a gap and every inductor a wire. It does not exist if anything rings for ever (an ideal LC loop) or grows for ever (a battery across an inductor); then no steps are shown.

Where some charge or flux has nowhere to go, \(G\) alone does not fix the end state: capacitors in series keep what they gathered while charging, and a capacitor cut off keeps its voltage. Those are modes with \(\lambda=0\). One backward-Euler step of length \(h\) much longer than every time constant, started from the stored charge, lands on the end state with an error proportional to \(1/h\); two lengths remove that error as well.

The worked solution never uses that matrix. It combines resistances in series and parallel; if one loop remains, \(I=\sum E/\sum R\), otherwise it writes the current law at each remaining node, treating nodes joined by a battery as one unknown plus an offset. The answer is then shared back out to each part. The steps are shown only if every resistor's current agrees with the matrix solution.

Capacitors that start empty act as one when they join the same two points (\(C=\sum C_i\)) or are in series (\(1/C=\sum 1/C_i\)); inductors the other way round. In series means that the same current must go through both, whatever lies between: with either one removed, the other is on no loop. Afterwards the charge \(Q=CV\) gives each capacitor its voltage \(Q/C_i\).

For one capacitor or inductor, \(R_{eq}\) is the resistance between its terminals with each battery replaced by a wire, and \(\tau=R_{eq}C\) or \(L/R_{eq}\). For a series RLC loop \(\alpha=R/2L\) and \(\omega_0=1/\sqrt{LC}\); when \(\alpha<\omega_0\) the first peak is \(V(1+e^{-\alpha\pi/\omega_d})\) at \(t=\pi/\omega_d\).

When a switch flips, each phase is solved in turn from the stored value \(x_0\) towards the phase's own final value: \(x(t')=x_\infty+(x_0-x_\infty)e^{-t'/\tau}\). Its value at the end of the phase starts the next one. Each \(\tau\) must match a natural frequency of the matrix equations, or no steps are shown.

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
