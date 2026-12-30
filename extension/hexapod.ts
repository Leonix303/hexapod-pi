/**
 * hexapod.ts - Pi-Extension: registriert die Hexapod-Tools (hexapod_forward, hexapod_backward, ...).
 * Jedes Tool ruft die CLI aus dem hexapod-Skill auf (scripts/hexapod.py).
 *
 * Wird von hexapod.cmd per `pi -e ...` geladen. Kein Kopieren noetig.
 */
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { Type } from "typebox";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

function agentDir(): string {
  return process.env.PI_CODING_AGENT_DIR || join(homedir(), ".pi", "agent");
}

function findScript(): string | null {
  const candidates = [
    process.env.HEXAPOD_SCRIPT,
    join(agentDir(), "skills", "hexapod", "scripts", "hexapod.py"),
    join(homedir(), ".agents", "skills", "hexapod", "scripts", "hexapod.py"),
  ].filter((p): p is string => Boolean(p));
  for (const p of candidates) {
    if (existsSync(p)) return p;
  }
  return null;
}

function pythonCandidates(): string[] {
  if (process.env.HEXAPOD_PYTHON) return [process.env.HEXAPOD_PYTHON];
  return process.platform === "win32" ? ["python", "py"] : ["python3", "python"];
}

type RunResult = { ok: boolean; text: string; enoent?: boolean };

function execOnce(python: string, script: string, args: string[], timeoutMs: number): Promise<RunResult> {
  return new Promise((resolve) => {
    execFile(python, [script, ...args], { timeout: timeoutMs, windowsHide: true }, (error, stdout, stderr) => {
      const out = String(stdout || "").trim();
      const err = String(stderr || "").trim();
      if (!error) {
        resolve({ ok: true, text: out || "OK" });
        return;
      }
      const enoent = (error as NodeJS.ErrnoException).code === "ENOENT";
      resolve({ ok: false, text: err || out || String(error), enoent });
    });
  });
}

async function runCli(args: string[], timeoutMs = 30000): Promise<{ ok: boolean; text: string }> {
  const script = findScript();
  if (!script) {
    return { ok: false, text: "hexapod.py nicht gefunden. hexapod.cmd starten (setzt HEXAPOD_SCRIPT) oder HEXAPOD_SCRIPT setzen." };
  }
  let last: RunResult = { ok: false, text: "kein Python gefunden" };
  for (const python of pythonCandidates()) {
    const res = await execOnce(python, script, args, timeoutMs);
    if (!res.enoent) return { ok: res.ok, text: res.text };
    last = { ok: false, text: "Python nicht gefunden (" + python + "). HEXAPOD_PYTHON setzen." };
  }
  return { ok: last.ok, text: last.text };
}

// ---------------------------------------------------------------- Tool-Definitionen

type ToolSpec = {
  name: string;
  description: string;
  parameters: any;
  args: (p: Record<string, any>) => string[];
  promptGuidelines?: string[];
  timeoutMs?: number;
};

const secondsParam = () =>
  Type.Object({
    seconds: Type.Optional(Type.Number({ description: "Seconds to move (0.1-10, default 2)" })),
  });

const TOOLS: ToolSpec[] = [
  {
    name: "hexapod_status",
    description: "Check the robot connection and read battery voltage and ultrasonic distance.",
    parameters: Type.Object({}),
    args: () => ["status"],
    promptGuidelines: ["Use hexapod_status first to check the robot connection before moving it."],
  },
  {
    name: "hexapod_forward",
    description: "Walk forward for the given seconds, then stop automatically. Uses the current speed.",
    parameters: secondsParam(),
    args: (p) => ["walk", "forward", "--seconds", String(p.seconds ?? 2)],
  },
  {
    name: "hexapod_backward",
    description: "Walk backward for the given seconds, then stop automatically. Uses the current speed.",
    parameters: secondsParam(),
    args: (p) => ["walk", "back", "--seconds", String(p.seconds ?? 2)],
  },
  {
    name: "hexapod_left",
    description: "Walk sideways to the left (strafe) for the given seconds, then stop automatically.",
    parameters: secondsParam(),
    args: (p) => ["walk", "left", "--seconds", String(p.seconds ?? 2)],
  },
  {
    name: "hexapod_right",
    description: "Walk sideways to the right (strafe) for the given seconds, then stop automatically.",
    parameters: secondsParam(),
    args: (p) => ["walk", "right", "--seconds", String(p.seconds ?? 2)],
  },
  {
    name: "hexapod_turn_left",
    description: "Turn in place to the left for the given seconds, then stop automatically.",
    parameters: secondsParam(),
    args: (p) => ["turn", "left", "--seconds", String(p.seconds ?? 2)],
  },
  {
    name: "hexapod_turn_right",
    description: "Turn in place to the right for the given seconds, then stop automatically.",
    parameters: secondsParam(),
    args: (p) => ["turn", "right", "--seconds", String(p.seconds ?? 2)],
  },
  {
    name: "hexapod_move",
    description: "Walk freely: x right (+), y forward (+), optional angle to rotate, then stop automatically.",
    parameters: Type.Object({
      x: Type.Number({ description: "Right/left, -35..35 (right is +)" }),
      y: Type.Number({ description: "Forward/back, -35..35 (forward is +)" }),
      angle: Type.Optional(Type.Number({ description: "Rotation in degrees, -60..60" })),
      seconds: Type.Optional(Type.Number({ description: "Seconds to move (0.1-10, default 2)" })),
    }),
    args: (p) => {
      const a = ["move", String(p.x), String(p.y), "--seconds", String(p.seconds ?? 2)];
      if (p.angle !== undefined && p.angle !== null) a.push("--angle", String(p.angle));
      return a;
    },
  },
  {
    name: "hexapod_stop",
    description: "Stop immediately and stand still.",
    parameters: Type.Object({}),
    args: () => ["stop"],
    promptGuidelines: ["Use hexapod_stop when finished or when the user says stop."],
  },
  {
    name: "hexapod_faster",
    description: "Increase the walking speed by one step (range 2-10, default 5).",
    parameters: Type.Object({}),
    args: () => ["speed", "up"],
  },
  {
    name: "hexapod_slower",
    description: "Decrease the walking speed by one step (range 2-10, default 5).",
    parameters: Type.Object({}),
    args: () => ["speed", "down"],
  },
  {
    name: "hexapod_distance",
    description: "Measure the ultrasonic distance in cm.",
    parameters: Type.Object({}),
    args: () => ["distance"],
  },
  {
    name: "hexapod_battery",
    description: "Read the battery voltage in V.",
    parameters: Type.Object({}),
    args: () => ["battery"],
  },
  {
    name: "hexapod_led",
    description: "Set the LED color (RGB, each 0-255).",
    parameters: Type.Object({
      r: Type.Number({ description: "Red 0..255" }),
      g: Type.Number({ description: "Green 0..255" }),
      b: Type.Number({ description: "Blue 0..255" }),
    }),
    args: (p) => ["led", String(p.r), String(p.g), String(p.b)],
  },
  {
    name: "hexapod_led_mode",
    description: "Set the LED effect: 0 off, 1 solid color, 2 color wipe, 3 theater chase, 4 rainbow, 5 rainbow cycle.",
    parameters: Type.Object({
      mode: Type.Integer({ description: "0..5" }),
    }),
    args: (p) => ["led-mode", String(p.mode)],
  },
  {
    name: "hexapod_buzzer",
    description: "Turn the buzzer on or off.",
    parameters: Type.Object({
      on: Type.Boolean({ description: "true = on, false = off" }),
    }),
    args: (p) => ["buzzer", p.on ? "on" : "off"],
  },
  {
    name: "hexapod_pose",
    description: "Shift the body: x/y -40..40, z -20..20.",
    parameters: Type.Object({
      x: Type.Number({ description: "-40..40" }),
      y: Type.Number({ description: "-40..40" }),
      z: Type.Number({ description: "-20..20" }),
    }),
    args: (p) => ["pose", String(p.x), String(p.y), String(p.z)],
  },
  {
    name: "hexapod_attitude",
    description: "Tilt the body: roll/pitch/yaw in degrees, each -15..15.",
    parameters: Type.Object({
      roll: Type.Number({ description: "-15..15" }),
      pitch: Type.Number({ description: "-15..15" }),
      yaw: Type.Number({ description: "-15..15" }),
    }),
    args: (p) => ["attitude", String(p.roll), String(p.pitch), String(p.yaw)],
  },
  {
    name: "hexapod_balance",
    description: "Run the IMU balance mode for the given seconds (default 5), then stop.",
    parameters: Type.Object({
      seconds: Type.Optional(Type.Number({ description: "1-10, default 5" })),
    }),
    args: (p) => ["balance", "--seconds", String(p.seconds ?? 5)],
  },
  {
    name: "hexapod_camera",
    description: "Pan/tilt the camera head: x 50..180, y 0..180.",
    parameters: Type.Object({
      x: Type.Number({ description: "50..180" }),
      y: Type.Number({ description: "0..180" }),
    }),
    args: (p) => ["camera", String(p.x), String(p.y)],
  },
  {
    name: "hexapod_photo",
    description: "Take a photo with the robot camera and save it as JPG. Returns the file path; read that file to look at the image.",
    parameters: Type.Object({}),
    args: () => ["photo"],
  },
  {
    name: "hexapod_servo",
    description: "Set a single servo directly: id 0..31, angle 0..180.",
    parameters: Type.Object({
      id: Type.Integer({ description: "Servo ID 0..31" }),
      angle: Type.Number({ description: "Angle 0..180" }),
    }),
    args: (p) => ["servo", String(p.id), String(p.angle)],
  },
  {
    name: "hexapod_power",
    description: "Switch servo power on or off. Off makes the robot go limp (it collapses), only use when lying flat.",
    parameters: Type.Object({
      on: Type.Boolean({ description: "true = servos powered, false = limp" }),
    }),
    args: (p) => ["power", p.on ? "on" : "off"],
  },
  {
    name: "hexapod_sequence",
    description:
      "Run several robot actions in ONE call, one after another (e.g. forward 3s, backward 2s, LED blue, stop). " +
      "Much faster than many single tool calls. Each step is {action, ...}; actions: forward, backward, left, right, " +
      "turn_left, turn_right, move (x,y,angle), stop, wait (seconds), led (r,g,b), led_mode (mode), buzzer (on), " +
      "pose (x,y,z), attitude (roll,pitch,yaw), balance (seconds), camera (x,y), servo (id,angle), power (on), " +
      "photo, distance, battery, faster, slower, speed (value).",
    parameters: Type.Object({
      steps: Type.Array(
        Type.Object({
          action: Type.String({ description: "Action name, e.g. forward, backward, turn_left, led, wait, stop" }),
          seconds: Type.Optional(Type.Number({ description: "Duration for movement/wait/balance" })),
          speed: Type.Optional(Type.Number({ description: "Speed 2..10, optional" })),
          x: Type.Optional(Type.Number()),
          y: Type.Optional(Type.Number()),
          z: Type.Optional(Type.Number()),
          angle: Type.Optional(Type.Number()),
          roll: Type.Optional(Type.Number()),
          pitch: Type.Optional(Type.Number()),
          yaw: Type.Optional(Type.Number()),
          r: Type.Optional(Type.Number()),
          g: Type.Optional(Type.Number()),
          b: Type.Optional(Type.Number()),
          mode: Type.Optional(Type.Number()),
          on: Type.Optional(Type.Boolean()),
          id: Type.Optional(Type.Number()),
          value: Type.Optional(Type.Number()),
        }),
        { description: "Steps executed in order" }
      ),
    }),
    args: (p) => ["sequence", JSON.stringify(p.steps ?? [])],
    timeoutMs: 180000,
    promptGuidelines: [
      "Use hexapod_sequence whenever the user asks for two or more robot actions in one request (walk, turn, LED, stop, wait); one call runs them in order.",
      "Do not read or grep hexapod.py or the project files to answer robot questions - the tool descriptions and tool results contain everything you need.",
    ],
  },
];

export default function (pi: ExtensionAPI) {
  for (const t of TOOLS) {
    pi.registerTool({
      name: t.name,
      label: t.name,
      description: t.description,
      parameters: t.parameters,
      promptGuidelines: t.promptGuidelines,
      async execute(_toolCallId, params) {
        const res = await runCli(t.args((params ?? {}) as Record<string, any>), t.timeoutMs ?? 30000);
        return {
          content: [{ type: "text", text: res.text }],
          details: { tool: t.name, ok: res.ok },
        };
      },
    });
  }
}
