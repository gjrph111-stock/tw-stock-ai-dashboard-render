const { createHash } = require("node:crypto");
const { readFile } = require("node:fs/promises");
const path = require("node:path");

function json(statusCode, body) {
  return {
    statusCode,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
    },
    body: JSON.stringify(body),
  };
}

function hashPin(pin) {
  return createHash("sha256").update(pin, "utf8").digest("hex");
}

async function readSnapshot() {
  const candidates = [
    path.join(process.cwd(), "private-data", "dashboard-data.json"),
    path.join(__dirname, "..", "..", "private-data", "dashboard-data.json"),
    path.join(__dirname, "private-data", "dashboard-data.json"),
    path.join("/var/task", "private-data", "dashboard-data.json"),
  ];
  for (const candidate of candidates) {
    try {
      const raw = await readFile(candidate, "utf8");
      return JSON.parse(raw);
    } catch {
      // Try the next bundled path.
    }
  }
  throw new Error("dashboard-data.json not found");
}

async function readBundledPinHash() {
  const candidates = [
    path.join(process.cwd(), "private-data", "auth.json"),
    path.join(__dirname, "..", "..", "private-data", "auth.json"),
    path.join(__dirname, "private-data", "auth.json"),
    path.join("/var/task", "private-data", "auth.json"),
  ];
  for (const candidate of candidates) {
    try {
      const raw = await readFile(candidate, "utf8");
      const payload = JSON.parse(raw);
      return String(payload.MOBILE_DASHBOARD_PIN_HASH || "").trim().toLowerCase();
    } catch {
      // Try the next bundled path.
    }
  }
  return "";
}

exports.handler = async (event) => {
  if (event.httpMethod === "OPTIONS") {
    return json(204, {});
  }
  if (event.httpMethod !== "POST") {
    return json(405, { ok: false, message: "請使用 POST 讀取資料。" });
  }

  const expectedHash = String(process.env.MOBILE_DASHBOARD_PIN_HASH || "").trim().toLowerCase() || await readBundledPinHash();
  if (!expectedHash) {
    return json(503, { ok: false, message: "尚未設定手機版 PIN_HASH，請先在 Netlify 環境變數設定 MOBILE_DASHBOARD_PIN_HASH。" });
  }

  let pin = "";
  try {
    const payload = JSON.parse(event.body || "{}");
    pin = String(payload.pin || "");
  } catch {
    return json(400, { ok: false, message: "PIN 格式錯誤。" });
  }

  if (!pin || hashPin(pin) !== expectedHash) {
    return json(401, { ok: false, message: "PIN 錯誤。" });
  }

  try {
    const data = await readSnapshot();
    return json(200, { ok: true, data });
  } catch {
    return json(503, { ok: false, message: "尚未建立手機版資料快照，請先在本機執行 build_mobile_snapshot.py。" });
  }
};
