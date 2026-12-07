// test_routing.js - WP4 tests for static/routing.js (same cases as Python)
// Run from the repo root: node --test server/tests/test_routing.js

// Node's built-in test runner and assertions (no npm install needed)
const test = require("node:test");
const assert = require("node:assert");
// fs reads files, path builds file paths
const fs = require("node:fs");
const path = require("node:path");

// The function under test (the same file the dashboard loads)
const { findRoute, WARNING_PENALTY } = require("../HttpServer/static/routing.js");

// The real demo building used by the hub
const demoBlueprint = JSON.parse(
    fs.readFileSync(path.join(__dirname, "..", "..", "config", "blueprint.json"), "utf8")
);
// Cases shared with test_routing.py, so Python and JS must agree
const cases = JSON.parse(
    fs.readFileSync(path.join(__dirname, "routing_cases.json"), "utf8")
).cases;

// One test per shared case, named after the case
for (const c of cases) {
    test(c.name, () => {
        // A case may bring its own small building; otherwise use the demo one
        const blueprint = c.blueprint || demoBlueprint;
        // Ask for the route and compare with the expected answer
        assert.deepStrictEqual(findRoute(blueprint, c.levels, c.start), c.expected);
    });
}

test("warning penalty is 50", () => {
    // WP0 contract: WARNING rooms add +50
    assert.strictEqual(WARNING_PENALTY, 50);
});
