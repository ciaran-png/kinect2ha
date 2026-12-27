#!/usr/bin/env python3
"""Generate selftest/TravelProbe.cs from src/Kinect2Ha.cs.

The probe checks the measurement behind hand_raise_min_travel_m: how far a hand
has climbed within the travel window. It is only a check of the program if it
runs the program's own code, so PushHeight, RiseOver and Sample are copied out
of src/Kinect2Ha.cs character for character, not typed again, and the copy
stops with an error if one of them is no longer found.

    python selftest/gen_probe.py          write selftest/TravelProbe.cs
    python selftest/gen_probe.py --check  exit 1 if the file on disk is out of date

Run it again after any change to those two functions. The probe needs no
sensor and no Kinect SDK, only the compiler:

    csc /nologo /out:TravelProbe.exe selftest\\TravelProbe.cs
    TravelProbe.exe                       (exit 0 = every case passed)
"""

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "src" / "Kinect2Ha.cs"
PROBE = HERE / "TravelProbe.cs"

TEMPLATE = """// TravelProbe.cs - generated, do not edit by hand. Regenerate with gen_probe.py.
//
// The hand-raise rule refuses a hand that has not climbed hand_raise_min_travel_m within
// hand_raise_travel_window_ms. A rule that refuses on a number nobody has checked can end
// every gesture, so the number is checked here. PushHeight, RiseOver and Sample below are
// copied character for character out of src/Kinect2Ha.cs by gen_probe.py; this program
// replays made-up heights of a hand through them at 30 Hz and checks the climb that the
// rule would see.
//
//   build: csc /nologo /out:TravelProbe.exe selftest\\TravelProbe.cs
//   run:   TravelProbe.exe          (exit 0 = every case passed)

using System;
using System.Collections.Generic;

namespace TravelProbe
{
__SAMPLE__

    internal static class Probe
    {
        private const int WIN = 2000;       // hand_raise_travel_window_ms
        private const double NEED = 0.25;   // hand_raise_min_travel_m
        private static int _fail;

__PUSH__

__RISE__

        // Replay a height track at 30 Hz and report the largest rise the gate would have seen
        // at any frame, which is exactly how EvalHand accumulates HandRaiseState.Rise.
        private static double Replay(double[] heights)
        {
            var buf = new List<Sample>();
            long t = 0;
            double best = 0;
            foreach (double h in heights)
            {
                PushHeight(buf, h, t, WIN);
                double r = RiseOver(buf);
                if (r > best) best = r;
                t += 33;
            }
            return best;
        }

        private static double[] Ramp(double from, double to, int frames)
        {
            var a = new double[frames];
            for (int i = 0; i < frames; i++) a[i] = from + (to - from) * i / (double)(frames - 1);
            return a;
        }

        private static double[] Flat(double at, int frames, double jitterM)
        {
            var a = new double[frames];
            var rnd = new Random(7);
            for (int i = 0; i < frames; i++) a[i] = at + (rnd.NextDouble() - 0.5) * 2.0 * jitterM;
            return a;
        }

        private static double[] Join(params double[][] parts)
        {
            var outp = new List<double>();
            foreach (double[] p in parts) outp.AddRange(p);
            return outp.ToArray();
        }

        private static void Check(string name, double got, bool wantPass)
        {
            bool pass = got + 1e-9 >= NEED;
            bool ok = pass == wantPass;
            if (!ok) _fail++;
            Console.WriteLine("{0,-46} rise={1,5:F2} m  gate={2,-6} want={3,-6} {4}",
                name, got, pass ? "OPEN" : "SHUT", wantPass ? "OPEN" : "SHUT", ok ? "ok" : "FAIL");
        }

        public static int Main()
        {
            Console.WriteLine("travel gate probe: window {0} ms, threshold {1:F2} m, 30 Hz\\n", WIN, NEED);

            // --- hands that are not raised -----------------------------------------------
            // A hand resting on a keyboard: 0.81 m, a centimetre of tracker jitter, for 30 s.
            Check("keyboard hand, still, 30 s",
                  Replay(Flat(0.81, 900, 0.01)), false);

            // Typing: the hand lifts a few centimetres and drops, over and over.
            var typing = new List<double>();
            for (int k = 0; k < 60; k++)
            {
                typing.AddRange(Ramp(0.80, 0.86, 5));
                typing.AddRange(Ramp(0.86, 0.80, 5));
            }
            Check("typing, 6 cm keystroke excursions",
                  Replay(typing.ToArray()), false);

            // A hand that was already up before the body was ever tracked. No history, so it
            // may claim nothing. This is the phantom / re-acquired-body case.
            Check("hand already high, no history",
                  Replay(Flat(1.95, 300, 0.01)), false);

            // --- genuine raises ----------------------------------------------------------
            // Side to overhead in half a second, held three seconds. The reference case.
            Check("raise 0.80 -> 1.95 m in 0.5 s, held 3 s",
                  Replay(Join(Flat(0.80, 60, 0.01), Ramp(0.80, 1.95, 15), Flat(1.95, 90, 0.01))), true);

            // A slow, deliberate raise: 1.5 s of climb.
            Check("raise 0.80 -> 1.95 m over 1.5 s",
                  Replay(Join(Flat(0.80, 60, 0.01), Ramp(0.80, 1.95, 45), Flat(1.95, 90, 0.01))), true);

            // A very slow one, 3 s, so the bottom of the climb ages out of the window before
            // the top arrives. The gate must still open.
            Check("raise 0.80 -> 1.95 m over 3.0 s",
                  Replay(Join(Flat(0.80, 60, 0.01), Ramp(0.80, 1.95, 90), Flat(1.95, 90, 0.01))), true);

            // Seated at a desk, raising from the keyboard. Shorter climb, still real.
            Check("seated raise 0.81 -> 1.35 m in 0.6 s",
                  Replay(Join(Flat(0.81, 60, 0.01), Ramp(0.81, 1.35, 18), Flat(1.35, 90, 0.01))), true);

            // The floor of what should count: exactly the threshold.
            Check("raise of exactly 0.25 m in 0.4 s",
                  Replay(Join(Flat(0.80, 60, 0.005), Ramp(0.80, 1.05, 12), Flat(1.05, 60, 0.005))), true);

            // A shrug, which must not count.
            Check("shrug, 0.12 m",
                  Replay(Join(Flat(0.80, 60, 0.01), Ramp(0.80, 0.92, 10), Flat(0.92, 60, 0.01))), false);

            Console.WriteLine();
            if (_fail == 0) Console.WriteLine("PROBE PASS: travel is measured, and it separates a raise from a resting hand.");
            else Console.WriteLine("PROBE FAIL: {0} case(s) wrong. Do not use the travel gate until this passes.", _fail);
            return _fail == 0 ? 0 : 1;
        }
    }
}
"""


def grab(source: str, start_marker: str, what: str) -> str:
    """Return the text from a signature to the brace that closes its body."""
    start = source.find(start_marker)
    if start < 0:
        sys.exit(f"FAIL: {what} not found in {SOURCE.name}")
    position = source.find("{", start)
    depth = 0
    while position < len(source):
        if source[position] == "{":
            depth += 1
        elif source[position] == "}":
            depth -= 1
            if depth == 0:
                return source[start : position + 1]
        position += 1
    sys.exit(f"FAIL: unbalanced braces in {what}")


def indent(block: str, spaces: int) -> str:
    """Indent every line of a block that is not blank."""
    pad = " " * spaces
    return "\n".join((pad + line) if line.strip() else line for line in block.split("\n"))


def generate() -> str:
    """Return the text of TravelProbe.cs for the source as it is now."""
    source = SOURCE.read_text(encoding="utf-8")
    sample = grab(source, "internal class Sample", "Sample class")
    push = grab(source, "internal static void PushHeight", "PushHeight")
    rise = grab(source, "internal static double RiseOver", "RiseOver")
    probe = TEMPLATE.replace("__SAMPLE__", indent(sample, 4))
    probe = probe.replace("__PUSH__", indent(push, 8))
    return probe.replace("__RISE__", indent(rise, 8))


def main() -> int:
    """Write the probe, or with --check only compare it with the file on disk."""
    probe = generate()
    if "--check" in sys.argv[1:]:
        if not PROBE.exists() or PROBE.read_text(encoding="utf-8") != probe:
            print("TravelProbe.cs is out of date: run selftest/gen_probe.py")
            return 1
        print("TravelProbe.cs matches src/Kinect2Ha.cs")
        return 0
    PROBE.write_text(probe, encoding="utf-8", newline="\n")
    print(f"wrote {PROBE.name} ({len(probe)} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
