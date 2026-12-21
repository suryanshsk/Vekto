const { spawnSync } = require('node:child_process');
const path = require('node:path');
const assert = require('node:assert/strict');
const { test } = require('node:test');

test('Electron loads the pill renderer and exits without starting the Core Hub', () => {
  const result = spawnSync(
    require('electron'),
    ['.', '--no-sandbox', '--smoke-test'],
    {
      cwd: path.resolve(__dirname, '..'),
      encoding: 'utf8',
      timeout: 60000,
    }
  );

  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr || result.stdout);
});
