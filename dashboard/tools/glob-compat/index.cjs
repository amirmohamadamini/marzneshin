// Jest 29, nyc, test-exclude and rimraf 3 still expect the glob 7 API.
const { callbackify } = require("node:util");
const { glob, globSync, hasMagic } = require("glob");

// These callers use native Windows paths and treat brace expansion as magic.
const defaults = {
    windowsPathsNoEscape: process.platform === "win32",
    magicalBraces: true,
};

module.exports = callbackify((pattern, options) => glob(pattern, { ...defaults, ...options }));
module.exports.sync = (pattern, options) => globSync(pattern, { ...defaults, ...options });
module.exports.hasMagic = (pattern) => hasMagic(pattern, defaults);
