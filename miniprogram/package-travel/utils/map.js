const cities = require('../data/china_cities');
const districts = require('../data/china_districts');
const WIDTH = 1000, X_SCALE = WIDTH / 62.5, Y_SCALE = X_SCALE / Math.cos(35.65 * Math.PI / 180), HEIGHT = 36.3 * Y_SCALE;
const project = (lng, lat) => ({ x: (lng - 73) * X_SCALE, y: (53.8 - lat) * Y_SCALE });
const clamp = (n, low, high) => Math.max(low, Math.min(high, n));
function fit(width, height) { const scale = Math.min(width / WIDTH, height / HEIGHT); return { scale, base: scale, x: (width - WIDTH * scale) / 2, y: (height - HEIGHT * scale) / 2 }; }
function screen(state, point) { return { x: state.x + point.x * state.scale, y: state.y + point.y * state.scale }; }
function zoom(state, focus, factor) { const scale = clamp(state.scale * factor, state.base * .85, state.base * 5), ratio = scale / state.scale;
  return { ...state, scale, x: focus.x - (focus.x - state.x) * ratio, y: focus.y - (focus.y - state.y) * ratio }; }
function thumbnails(visited, state, width, height, hidden, revealed) {
  const shown = hidden ? visited.filter((c) => revealed.includes(c.name)) : state.scale >= state.base * 1.5 ? visited : [];
  const cards = shown.map((c) => { const point = screen(state, project(c.lng, c.lat)); return { ...c, dotX: point.x, dotY: point.y, left: point.x + 6, top: point.y - 72, count: c.trips.length }; });
  for (let pass = 0; pass < 60; pass++) {
    let moved = false;
    for (let i = 0; i < cards.length; i++) for (let j = i + 1; j < cards.length; j++) {
      const a = cards[i], b = cards[j], ox = 92 - Math.abs(a.left - b.left), oy = 88 - Math.abs(a.top - b.top);
      if (ox <= 0 || oy <= 0) continue; moved = true;
      if (ox < oy) { const push = ox / 2 + .5, dir = a.left <= b.left ? -1 : 1; a.left += dir * push; b.left -= dir * push; }
      else { const push = oy / 2 + .5, dir = a.top <= b.top ? -1 : 1; a.top += dir * push; b.top -= dir * push; }
    }
    if (!moved) break;
  }
  return cards.filter((c) => c.left > -84 && c.left < width && c.top > -80 && c.top < height);
}
const cityPoints = cities.map((c, key) => ({ key, name: c.name, ...project(c.lng, c.lat) }));
const districtPoints = districts.map((c, key) => ({ key, name: c.name, ...project(c.lng, c.lat) }));
function labels(state, width, height, rows) {
  const occupied = [];
  return rows.filter((row) => {
    const p = screen(state, row), box = { left: p.x + 4, top: p.y - 2, right: p.x + 8 + row.name.length * 11, bottom: p.y + 14 };
    if (p.x < 0 || p.y < 0 || box.right > width || box.bottom > height) return false;
    if (occupied.some((b) => box.left < b.right && box.right > b.left && box.top < b.bottom && box.bottom > b.top)) return false;
    occupied.push(box); return true;
  });
}
module.exports = { WIDTH, HEIGHT, project, screen, fit, zoom, clamp, thumbnails, labels, cityPoints, districtPoints, cities, districts };
