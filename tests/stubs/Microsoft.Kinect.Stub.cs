// Microsoft.Kinect.Stub.cs - a stand-in for compilation only.
//
// This is NOT Microsoft's Microsoft.Kinect assembly and holds none of its code. It declares,
// with empty bodies, only the types and members of the Microsoft.Kinect namespace that
// src/Kinect2Ha.cs names, so that a machine without the Kinect for Windows SDK 2.0 (the CI
// runner) can check that the program still compiles. Nothing here talks to a sensor:
// KinectSensor.GetDefault() returns null, and a program built against this file exits with
// "no Kinect sensor".
//
// To build the real program, install the SDK and run build.cmd, which references the
// assembly the SDK installs. Never ship a build made against this file.
//
// The enum values are the ones the SDK documents, because the program sends two of them as
// numbers (TrackingState and FrameEdges, in the optional joint stream). Each enum lists only
// the members the program names. tests/test_stub.py checks this file against the program.
//
// C# 5 only, like the program: it is compiled by the same in-box compiler.

using System;
using System.Collections.Generic;

namespace Microsoft.Kinect
{
    // Stand-in for compilation only.
    public enum JointType
    {
        SpineBase = 0,
        SpineMid = 1,
        Neck = 2,
        Head = 3,
        ShoulderLeft = 4,
        ElbowLeft = 5,
        WristLeft = 6,
        HandLeft = 7,
        ShoulderRight = 8,
        ElbowRight = 9,
        WristRight = 10,
        HandRight = 11,
        AnkleLeft = 14,
        FootLeft = 15,
        AnkleRight = 18,
        FootRight = 19,
        SpineShoulder = 20,
        HandTipLeft = 21,
        ThumbLeft = 22,
        HandTipRight = 23,
        ThumbRight = 24
    }

    // Stand-in for compilation only.
    public enum TrackingState
    {
        NotTracked = 0,
        Inferred = 1,
        Tracked = 2
    }

    // Stand-in for compilation only.
    public enum HandState
    {
        NotTracked = 1,
        Open = 2,
        Closed = 3,
        Lasso = 4
    }

    // Stand-in for compilation only.
    public enum TrackingConfidence
    {
        High = 1
    }

    // Stand-in for compilation only. The program casts Body.ClippedEdges to a number and
    // names no member; None is here so that the enum is not empty.
    [Flags]
    public enum FrameEdges
    {
        None = 0
    }

    // Stand-in for compilation only.
    public struct CameraSpacePoint
    {
        public float X;
        public float Y;
        public float Z;
    }

    // Stand-in for compilation only.
    public struct Vector4
    {
        public float X;
        public float Y;
        public float Z;
        public float W;
    }

    // Stand-in for compilation only.
    public struct Joint
    {
        public CameraSpacePoint Position;
        public TrackingState TrackingState;
    }

    // Stand-in for compilation only.
    public sealed class Body
    {
        private Body() { }

        public bool IsTracked { get { return false; } }
        public ulong TrackingId { get { return 0; } }
        public IReadOnlyDictionary<JointType, Joint> Joints { get { return null; } }
        public HandState HandLeftState { get { return HandState.NotTracked; } }
        public HandState HandRightState { get { return HandState.NotTracked; } }
        public TrackingConfidence HandLeftConfidence { get { return TrackingConfidence.High; } }
        public TrackingConfidence HandRightConfidence { get { return TrackingConfidence.High; } }
        public FrameEdges ClippedEdges { get { return FrameEdges.None; } }
    }

    // Stand-in for compilation only.
    public sealed class BodyFrame : IDisposable
    {
        private BodyFrame() { }

        public int BodyCount { get { return 0; } }
        public Vector4 FloorClipPlane { get { return new Vector4(); } }
        public TimeSpan RelativeTime { get { return TimeSpan.Zero; } }
        public void GetAndRefreshBodyData(IList<Body> bodies) { }
        public void Dispose() { }
    }

    // Stand-in for compilation only.
    public sealed class BodyFrameReference
    {
        private BodyFrameReference() { }

        public BodyFrame AcquireFrame() { return null; }
    }

    // Stand-in for compilation only.
    public sealed class BodyFrameArrivedEventArgs : EventArgs
    {
        private BodyFrameArrivedEventArgs() { }

        public BodyFrameReference FrameReference { get { return null; } }
    }

    // Stand-in for compilation only.
    public sealed class BodyFrameReader : IDisposable
    {
        private BodyFrameReader() { }

        public event EventHandler<BodyFrameArrivedEventArgs> FrameArrived { add { } remove { } }
        public void Dispose() { }
    }

    // Stand-in for compilation only.
    public sealed class BodyFrameSource
    {
        private BodyFrameSource() { }

        public BodyFrameReader OpenReader() { return null; }
    }

    // Stand-in for compilation only.
    public sealed class IsAvailableChangedEventArgs : EventArgs
    {
        private IsAvailableChangedEventArgs() { }

        public bool IsAvailable { get { return false; } }
    }

    // Stand-in for compilation only.
    public sealed class KinectSensor
    {
        private KinectSensor() { }

        public static KinectSensor GetDefault() { return null; }
        public event EventHandler<IsAvailableChangedEventArgs> IsAvailableChanged { add { } remove { } }
        public BodyFrameSource BodyFrameSource { get { return null; } }
        public void Open() { }
        public void Close() { }
    }
}
