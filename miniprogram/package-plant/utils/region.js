const catalog = require('../data/weather-regions');
const MUNICIPALITIES = ['北京市', '天津市', '上海市', '重庆市'];
const DIRECT = ['省直辖县级行政区划', '自治区直辖县级行政区划', '市辖区', '县'];
const cityKey = (v) => v.replace(/市$/, '');

// 区县数据不足时明确使用城市或省级参考点，不把代表坐标称为手机位置。
function resolveRegion(value) {
  if (!Array.isArray(value) || value.length !== 3 || value.some((v) => typeof v !== 'string' || !v.trim() || v.length > 30)) return null;
  const names = value.map((v) => v.trim()), [province, city, district] = names;
  if (!Object.prototype.hasOwnProperty.call(catalog.provinces, province)) return null;
  const label = names.join(' / ');
  if (label.length > 60) return null;
  const key = cityKey(city), direct = MUNICIPALITIES.includes(province) || DIRECT.includes(city);
  let row = catalog.districts.find((r) => r[0] === province && r[1] === key && r[2] === district);
  if (!row && direct) {
    const matches = catalog.districts.concat(catalog.cities).filter((r) => r[0] === province && r[2] === district);
    const points = new Set(matches.map((r) => r[3] + ',' + r[4]));
    if (points.size === 1) row = matches[0];
  }
  if (row) return { values: names, label, latitude: row[3], longitude: row[4], queryName: district, level: 'district', note: '天气使用所选区县的参考坐标。' };
  row = catalog.cities.find((r) => r[0] === province && r[1] === key);
  if (row) return { values: names, label, latitude: row[3], longitude: row[4], queryName: city, level: 'city', note: '区县参考坐标暂缺，天气按「' + city + '」查询。' };
  const point = catalog.provinces[province];
  return { values: names, label, latitude: point[0], longitude: point[1], queryName: province, level: 'province', note: '该城市参考坐标暂缺，天气按「' + province + '」查询。' };
}
function savedRegion(row) {
  if (!row || typeof row.location_label !== 'string') return null;
  const region = resolveRegion(row.location_label.split(' / '));
  return region && Math.abs(region.latitude - row.latitude) < 0.000001 && Math.abs(region.longitude - row.longitude) < 0.000001 ? region : null;
}
module.exports = { resolveRegion, savedRegion };
