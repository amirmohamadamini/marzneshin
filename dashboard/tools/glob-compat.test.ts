// @vitest-environment node
import { mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";
import { expect, test } from "vitest";

// Resolve through Storybook to exercise the installed pnpm overrides.
const runner = createRequire(createRequire(import.meta.url).resolve("@storybook/test-runner"));
const nyc = createRequire(runner.resolve("nyc"));

test("nyc's test-exclude supports synchronous and promisified file discovery", async () => {
    const TestExclude = nyc("test-exclude");
    const cwd = mkdtempSync(join(tmpdir(), "dashboard-coverage-"));
    try {
        writeFileSync(join(cwd, "main.js"), "");
        writeFileSync(join(cwd, "skip.js"), "");
        const files = new TestExclude({ cwd, exclude: ["skip.js"] });
        expect(files.globSync()).toEqual(["main.js"]);
        expect(await files.glob()).toEqual(["main.js"]);
    } finally {
        rmSync(cwd, { recursive: true, force: true });
    }
});

test("rimraf expands only matching files via glob callbacks", async () => {
    const rimraf = promisify(nyc("rimraf"));
    const cwd = mkdtempSync(join(tmpdir(), "dashboard-cleanup-"));
    try {
        writeFileSync(join(cwd, "remove.tmp"), "");
        writeFileSync(join(cwd, "keep.txt"), "");
        await rimraf(join(cwd, "*.tmp"));
        expect(readdirSync(cwd)).toEqual(["keep.txt"]);
    } finally {
        rmSync(cwd, { recursive: true, force: true });
    }
});
