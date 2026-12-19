// The review page script as the browser receives it: ui/js/*.js joined in file-name order.
const fs = require('fs');
const path = require('path');

const dir = path.join(__dirname, '..', 'ui', 'js');

module.exports = () =>
  fs
    .readdirSync(dir)
    .filter((name) => name.endsWith('.js'))
    .sort()
    .map((name) => fs.readFileSync(path.join(dir, name), 'utf8'))
    .join('');
