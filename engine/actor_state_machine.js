// Deterministic Actor State Machine for HyperFrames (30/60fps safe)
window.RIG_REGISTRY = window.RIG_REGISTRY || {};

class ActorStateMachine {
  constructor(initialState = "IDLE") {
    this.state = initialState;
    this.stateStartTime = 0;
  }

  setState(nextState, timeSec = 0) {
    if (this.state !== nextState) {
      this.state = nextState;
      this.stateStartTime = timeSec;
    }
  }

  getElapsed(timeSec) {
    return Math.max(0, timeSec - this.stateStartTime);
  }

  // Deterministic blink (returns true during blink window)
  isBlinking(timeSec, seed = 0) {
    const cycle = (timeSec + seed * 1.37) % 3.4;
    return cycle > 3.26;
  }

  // Deterministic breathing factor (0..1)
  breathWave(timeSec, speed = 2.6, seed = 0) {
    return 0.5 + 0.5 * Math.sin(timeSec * speed + seed);
  }

  // Deterministic mouth openness (0..1) when speaking
  talkWave(timeSec, isSpeaking, speed = 15.0) {
    if (!isSpeaking) return 0;
    return Math.abs(Math.sin(timeSec * speed));
  }
}

window.ActorStateMachine = ActorStateMachine;
