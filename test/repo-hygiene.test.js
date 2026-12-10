"use strict";
// Guards for the repository itself rather than the running app: no secrets or credentials committed,
// a Dockerfile that ships what the server needs and nothing else, workflows without injection risks, and
// a compose file that does not expose services. Several checks are written for review findings that are not
// fixed yet (SECURITY_REVIEW.md); those are skipped until the fix, see testlib/pending.js.

const { describe, it } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const pending = require("../testlib/pending");

const ROOT = path.join(__dirname, "..");
const read = (rel) => fs.readFileSync(path.join(ROOT, rel), "utf8");

// ---------------------------------------------------------------------------------------------------
// Secret scan
// ---------------------------------------------------------------------------------------------------

const SECRET_PATTERNS = [
  ["private key block", /-----BEGIN [A-Z ]*PRIVATE KEY-----/],
  ["AWS access key id", /\bAKIA[0-9A-Z]{16}\b/],
  ["GitHub token", /\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,})/],
  ["Slack token", /\bxox[baprs]-[A-Za-z0-9-]{10,}/],
  ["API key (sk-...)", /\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}/],
  ["JSON web token", /\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}/],
  ["MongoDB URI with a password", /mongodb(?:\+srv)?:\/\/[^\s:@/]+:[^\s@/]+@/],
  ["a webhook URL with its secret path", /\/hooks\/[a-z0-9_-]+\/[0-9a-f]{32}\b/],
  ["a secret assigned a long value", /\b(?:API_TOKEN|[A-Z_]*PASSWORD|[A-Z_]*SECRET|[A-Z_]*PASSWD)\s*[=:]\s*["']?[A-Za-z0-9+/_=-]{16,}/],
];

function scanText(text) {
  const found = [];
  text.split("\n").forEach((line, i) => {
    for (const [name, pattern] of SECRET_PATTERNS) if (pattern.test(line)) found.push({ line: i + 1, name });
  });
  return found;
}

// Everything that would be committed. Skipped: dependencies and reports, binary files, the test code
// itself (it holds deliberately fake tokens), and a developer's own git-ignored .env.
const SKIP_DIRS = new Set(["node_modules", "coverage", ".git", "test", "testlib"]);
const SKIP_EXT = /\.(png|jpe?g|gif|webp|ico|zip|gz|pdf)$/i;
function* walk(dir = ROOT, rel = "") {
  for (const entry of fs.readdirSync(path.join(dir, rel), { withFileTypes: true })) {
    const r = rel ? `${rel}/${entry.name}` : entry.name;
    if (entry.isDirectory()) { if (!SKIP_DIRS.has(entry.name)) yield* walk(dir, r); }
    else if (entry.isFile() && !SKIP_EXT.test(entry.name) && entry.name !== ".env") yield r;
  }
}

describe("secrets and personal data", () => {
  it("no file in the repository contains a credential, key, token or webhook secret", () => {
    const problems = [];
    for (const rel of walk()) {
      const stat = fs.statSync(path.join(ROOT, rel));
      if (stat.size > 1024 * 1024) continue;
      for (const hit of scanText(read(rel))) problems.push(`${rel}:${hit.line} looks like a ${hit.name}`);
    }
    assert.deepEqual(problems, [], "values are not printed on purpose; open the file at that line");
  });

  it("the example settings file ships with the token left empty", () => {
    assert.match(read(".env.example"), /^API_TOKEN=\s*$/m);
  });

  it("the scanner itself recognises the things it is meant to catch (so a pass above means something)", () => {
    // Built from pieces so this file never contains a string that real secret scanners would flag.
    const samples = {
      "private key block": "-----BEGIN " + "RSA PRIVATE KEY-----",
      "AWS access key id": "AKIA" + "ABCDEFGHIJKLMNOP",
      "GitHub token": "gh" + "p_" + "a".repeat(36),
      "Slack token": "xo" + "xb-" + "1234567890-abcdefghij",
      "API key (sk-...)": "s" + "k-" + "a".repeat(30),
      "JSON web token": ["eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiIxMjM0NTY3ODkwIn0", "abcDEF123_-xyz"].join("."),
      "MongoDB URI with a password": "mongodb://admin:" + "hunter2@db:27017",
      "a webhook URL with its secret path": "https://example.com/hooks/demo/" + "0123456789abcdef".repeat(2),
      "a secret assigned a long value": "API_TOKEN=" + "a1b2c3d4".repeat(4),
    };
    for (const [name, sample] of Object.entries(samples)) {
      assert.ok(scanText(sample).some((h) => h.name === name), `${name} not recognised`);
    }
  });

  it("the scanner leaves harmless text alone", () => {
    for (const text of [
      "API_TOKEN=", "API_TOKEN=<your token here>", "# Generate one with: openssl rand -hex 32",
      "mongodb://mongo:27017", "mongodb://localhost:27017", "https://<your-site>/hooks/demo/<32 hex>",
      "DEMO_ACCOUNT=", "the password field", "docker compose logs | grep \"webhook\"",
    ]) assert.deepEqual(scanText(text), [], text);
  });
});

// ---------------------------------------------------------------------------------------------------
// Docker image
// ---------------------------------------------------------------------------------------------------

describe("Dockerfile", () => {
  const dockerfile = read("Dockerfile");
  const copies = dockerfile.split("\n").filter((l) => /^COPY\s/.test(l)).map((l) => l.replace(/^COPY\s+/, "").split(/\s+/).slice(0, -1)).flat();

  it("copies everything the server needs at run time: server.js, lib/, endpoints/ and public/", () => {
    for (const needed of ["server.js", "lib", "endpoints", "public", "package.json"]) {
      assert.ok(copies.includes(needed), `${needed} is not copied into the image`);
    }
  });

  it("does not copy tests, test tooling, local settings or reports into the image", () => {
    for (const name of copies) assert.doesNotMatch(name, /^(test|testlib|coverage|badges|\.env|\.github|junit\.xml)/, name);
  });

  it("installs only production dependencies and runs as a non-root user", () => {
    assert.match(dockerfile, /npm (?:install|ci) --omit=dev/);
    assert.match(dockerfile, /^USER node$/m);
  });

  it("every directory the server loads code from exists in the repository", () => {
    for (const dir of ["lib", "endpoints", "public"]) assert.ok(fs.statSync(path.join(ROOT, dir)).isDirectory(), dir);
  });

  it("ships only runtime code from endpoints/: no tests, test helpers, docs or example settings", () => {
    // Applies each .dockerignore pattern (with ** and *) to the files that really exist under endpoints/.
    const toRegex = (pattern) => new RegExp("^" + pattern.replace(/\*\*\/|\*\*|\*|\?|[.+^${}()|[\]\\]/g, (m) => (
      m === "**/" ? "(?:.*/)?" : m === "**" ? ".*" : m === "*" ? "[^/]*" : m === "?" ? "[^/]" : "\\" + m
    )) + "$");
    const star = toRegex("endpoints/**/*.test.js");
    assert.ok(star.test("endpoints/hooks/demo/demo.test.js") && star.test("endpoints/logo.test.js"), "matches nested and top-level tests");
    assert.ok(!star.test("endpoints/hooks/demo/demo.js") && !star.test("endpoints/hooks/demo/demo.test.json"), "does not match endpoint code");
    const patterns = read(".dockerignore").split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("#")).map(toRegex);
    const shipped = [];
    (function find(rel) {
      for (const e of fs.readdirSync(path.join(ROOT, rel), { withFileTypes: true })) {
        const r = `${rel}/${e.name}`;
        if (e.isDirectory()) find(r); else if (!patterns.some((re) => re.test(r))) shipped.push(r);
      }
    })("endpoints");
    for (const file of ["logo.js", "mind.js", "background.js"]) assert.ok(shipped.includes(`endpoints/${file}`), `endpoints/${file} must ship: ${shipped.join(", ")}`);
    for (const f of shipped) {
      assert.match(f, /\.js$/, `${f} is not code`);
      assert.doesNotMatch(f, /\.test\.js$|\/_testkit\.js$/, `${f} is test code`);
    }
  });

  it("does not leave .env or version-control data in the build context", () => {
    const ignore = read(".dockerignore").split("\n").map((l) => l.trim());
    for (const entry of [".env", ".env.*", ".git", "node_modules"]) assert.ok(ignore.includes(entry), `.dockerignore lacks ${entry}`);
  });
});

describe(".gitignore", () => {
  const lines = read(".gitignore").split("\n").map((l) => l.trim());

  it("keeps .env and node_modules out of the repository", () => {
    assert.ok(lines.includes(".env"));
    assert.ok(lines.includes("node_modules/"));
  });

  it("keeps test reports out, so a run never leaves files to commit by accident", () => {
    assert.ok(lines.includes("coverage/"));
    assert.ok(lines.includes("junit.xml"));
  });

  it("also ignores .env.local, .env.production and similar, but keeps .env.example", () => {
    assert.ok(lines.includes(".env.*"), ".env.* is not ignored");
    assert.ok(lines.includes("!.env.example"), ".env.example must stay tracked");
  });
});

// ---------------------------------------------------------------------------------------------------
// docker-compose.yml (a small line-based reader: enough for this file's plain layout)
// ---------------------------------------------------------------------------------------------------

function parseCompose(text) {
  const services = {};
  let current = null;
  let key = null;
  let inServices = false;
  for (const raw of text.split("\n")) {
    const line = raw.replace(/\s+#.*$/, "").replace(/\s+$/, "");
    if (!line.trim() || line.trim().startsWith("#")) continue;
    if (/^\S/.test(line)) { inServices = /^services:/.test(line); current = null; continue; }
    if (!inServices) continue;
    let m;
    if ((m = /^ {2}([A-Za-z0-9_.-]+):$/.exec(line))) { current = services[m[1]] = { name: m[1], image: null, build: false, ports: [], keys: new Set(), env: [] }; key = null; continue; }
    if (!current) continue;
    if ((m = /^ {4}([A-Za-z_]+):\s*(.*)$/.exec(line))) {
      key = m[1];
      current.keys.add(key);
      if (key === "image") current.image = m[2].replace(/^["']|["']$/g, "");
      if (key === "build") current.build = true;
      continue;
    }
    if ((m = /^ {6}-\s+(.*)$/.exec(line)) && key === "ports") current.ports.push(m[1].replace(/^["']|["']$/g, ""));
    else if ((m = /^ {6}-?\s*([A-Za-z0-9_]+)\s*[:=]/.exec(line)) && key === "environment") current.env.push(m[1]);
  }
  return services;
}

// "127.0.0.1:27018:27017" -> { host: "127.0.0.1" }; "6969:3000" and "${APP_PORT:-8181}:8181" -> { host: "all interfaces" }
function portBinding(spec) {
  const parts = spec.replace(/\$\{[^}]*\}/g, "VAR").split(":");
  return { host: parts.length >= 3 ? parts[0] : "all interfaces" };
}

describe("docker-compose.yml", () => {
  const services = parseCompose(read("docker-compose.yml"));
  const app = Object.values(services).find((s) => s.build);
  const others = Object.values(services).filter((s) => s !== app);

  it("is read correctly by the small reader used below", () => {
    assert.ok(app, "the service built from this repository");
    assert.ok(services.mongo, "a mongo service");
    assert.equal(services.mongo.image, "mongo:7");
    assert.ok(app.ports.length >= 1);
  });

  it("the reader understands the different port forms", () => {
    assert.deepEqual(portBinding("127.0.0.1:27018:27017"), { host: "127.0.0.1" });
    assert.deepEqual(portBinding("6969:3000"), { host: "all interfaces" });
    assert.deepEqual(portBinding("${APP_PORT:-8181}:8181"), { host: "all interfaces" });
    assert.deepEqual(portBinding("8080"), { host: "all interfaces" });
  });

  it("MongoDB itself is never published on all interfaces", () => {
    for (const spec of services.mongo.ports) assert.equal(portBinding(spec).host, "127.0.0.1", spec);
  });

  // Review finding F17: the compose file also starts a MongoDB web console (compooss) on port 6969, on
  // every interface, with no login that its documentation mentions. Anyone who can reach that port can
  // read and change the database.
  it("no helper service is published beyond the local machine", pending("F17"), () => {
    for (const s of others) {
      for (const spec of s.ports) assert.equal(portBinding(spec).host, "127.0.0.1", `${s.name} publishes ${spec} on all interfaces`);
    }
  });

  it("every image is pinned to a version, not :latest or untagged", pending("F17"), () => {
    for (const s of Object.values(services).filter((x) => x.image)) {
      assert.match(s.image, /:[^:/]+$|@sha256:/, `${s.name} uses ${s.image}`);
      assert.doesNotMatch(s.image, /:latest$/, `${s.name} uses ${s.image}`);
    }
  });

  it("MongoDB requires a login", pending("F4"), () => {
    assert.ok(services.mongo.env.includes("MONGO_INITDB_ROOT_USERNAME"), "no MONGO_INITDB_ROOT_USERNAME");
  });

  it("the app container is read-only, drops capabilities and cannot gain privileges", pending("F5"), () => {
    assert.ok(app.keys.has("read_only"), "read_only");
    assert.ok(app.keys.has("cap_drop"), "cap_drop");
    assert.ok(app.keys.has("security_opt"), "security_opt");
  });
});

// ---------------------------------------------------------------------------------------------------
// GitHub workflows
// ---------------------------------------------------------------------------------------------------

/** Problems that make a workflow riskier than it needs to be. */
function lintWorkflow(text) {
  const problems = [];
  const lines = text.split("\n");

  // 1. ${{ ... }} expressions inside run: scripts are pasted into the shell, so a branch name or title can
  //    become code. Pass values through env: and read them as "$VAR" instead.
  for (let i = 0; i < lines.length; i++) {
    const m = /^(\s*)(- )?run:\s*(.*)$/.exec(lines[i]);
    if (!m) continue;
    const keyIndent = m[1].length + (m[2] ? m[2].length : 0);
    let body = /^[|>][+-]?\s*$/.test(m[3]) ? "" : m[3];
    for (let j = i + 1; j < lines.length; j++) {
      const indent = /^(\s*)/.exec(lines[j])[1].length;
      if (lines[j].trim() && indent <= keyIndent) break;
      body += "\n" + lines[j];
    }
    if (/\$\{\{/.test(body)) problems.push(`line ${i + 1}: an expression inside a run: script`);
  }

  // 2. Actions pinned to a full commit id, so a moved tag cannot change what runs with the token.
  lines.forEach((line, i) => {
    const m = /^\s*(?:- )?uses:\s*([^\s#]+)/.exec(line);
    if (m && !m[1].startsWith("./") && !m[1].startsWith("docker://") && !/@[0-9a-f]{40}$/.test(m[1])) {
      problems.push(`line ${i + 1}: ${m[1]} is not pinned to a commit`);
    }
  });

  // 3. Some permissions: block, so the token does not default to broad access.
  if (!/^\s*permissions:/m.test(text)) problems.push("no permissions: block");
  return problems;
}

describe("GitHub workflows", () => {
  const dir = path.join(ROOT, ".github", "workflows");

  it("the linter catches what it is meant to (so a clean result means something)", () => {
    const bad = [
      "name: x", "on: push", "jobs:", "  a:", "    steps:",
      "      - uses: actions/checkout@v5",
      "      - run: echo \"${{ github.head_ref }}\"",
      "      - name: multi-line",
      "        run: |",
      "          gh pr create --head \"${{ github.ref_name }}\"",
    ].join("\n");
    const found = lintWorkflow(bad);
    assert.ok(found.some((p) => /not pinned/.test(p)), found.join("; "));
    assert.equal(found.filter((p) => /expression inside a run/.test(p)).length, 2);
    assert.ok(found.some((p) => /no permissions/.test(p)));

    const good = [
      "permissions:", "  contents: read", "jobs:", "  a:", "    steps:",
      "      - uses: actions/checkout@" + "a".repeat(40) + " # v5",
      "      - name: safe",
      "        env:", "          BRANCH: ${{ github.ref_name }}",
      "        run: |", "          echo \"$BRANCH\"",
    ].join("\n");
    assert.deepEqual(lintWorkflow(good), []);
  });

  it("the tests workflow follows all three rules", () => {
    assert.deepEqual(lintWorkflow(fs.readFileSync(path.join(dir, "tests-node.yml"), "utf8")), []);
  });

  it("the auto pull request workflow follows them too", () => {
    assert.deepEqual(lintWorkflow(fs.readFileSync(path.join(dir, "auto-pr.yml"), "utf8")), []);
  });
});

// ---------------------------------------------------------------------------------------------------
// Layout of endpoints/hooks/: one folder per hook, with that hook's tests beside it
// ---------------------------------------------------------------------------------------------------

describe("endpoints/hooks/ layout", () => {
  const hooksDir = path.join(ROOT, "endpoints", "hooks");
  // Git does not keep an empty folder, so with every hook removed there may be no endpoints/hooks/ at all.
  const entries = fs.existsSync(hooksDir) ? fs.readdirSync(hooksDir, { withFileTypes: true }) : [];
  const folders = entries.filter((e) => e.isDirectory() && !/^[._]/.test(e.name));

  it("has no hook file loose in endpoints/hooks/ (each hook gets a folder of its own)", () => {
    const loose = entries.filter((e) => e.isFile() && e.name.endsWith(".js")).map((e) => e.name);
    assert.deepEqual(loose, []);
  });

  for (const folder of folders) {
    describe(`hooks/${folder.name}/`, () => {
      const files = fs.readdirSync(path.join(hooksDir, folder.name));
      const testDir = path.join(hooksDir, folder.name, "test");
      const tests = fs.existsSync(testDir) ? fs.readdirSync(testDir).filter((f) => f.endsWith(".test.js")) : [];
      const code = files.filter((f) => f.endsWith(".js") && !f.endsWith(".test.js") && !/^[._]/.test(f));

      it(`has its endpoint in ${folder.name}.js`, () => {
        assert.ok(code.includes(`${folder.name}.js`), `expected ${folder.name}.js, found ${code.join(", ") || "no .js files"}`);
      });

      it("has its own tests in a test/ folder inside it", () => {
        assert.ok(tests.length > 0, "no *.test.js files in test/");
      });

      it("keeps every test file in test/, none loose beside the endpoint", () => {
        assert.deepEqual(files.filter((f) => f.endsWith(".test.js")), []);
      });

      it("keeps only test files and test data in test/ (helpers shared by its tests sit beside the endpoint as _testkit.js)", () => {
        // Node runs every .js file inside a folder named test as a test, so a helper there would count as a (empty) test.
        const stray = fs.existsSync(testDir) ? fs.readdirSync(testDir).filter((f) => f.endsWith(".js") && !f.endsWith(".test.js")) : [];
        assert.deepEqual(stray, []);
      });

      it("has a README.md saying what is in the folder", () => {
        assert.ok(files.includes("README.md"));
      });
    });
  }

  it("keeps hook tests out of the root test/ folder (that one is for the server and shared code)", () => {
    for (const folder of folders) {
      const misplaced = fs.readdirSync(path.join(ROOT, "test")).filter((f) => f.toLowerCase().includes(folder.name));
      assert.deepEqual(misplaced, [], `tests for the ${folder.name} hook belong in endpoints/hooks/${folder.name}/`);
    }
  });
});
