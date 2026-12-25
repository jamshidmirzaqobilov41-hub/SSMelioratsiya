const letters = {
  ş: 'sh', Ş: 'Sh', ç: 'ch', Ç: 'Ch', ö: "o'", Ö: "O'", ğ: "g'", Ğ: "G'",
};
const units = ['nol', 'bir', 'ikki', 'uch', "to'rt", 'besh', 'olti', 'yetti', 'sakkiz', "to'qqiz"];
const tens = ['', "o'n", 'yigirma', "o'ttiz", 'qirq', 'ellik', 'oltmish', 'yetmish', 'sakson', "to'qson"];
const scales = ['', 'ming', 'million', 'milliard', 'trillion', 'kvadrillion', 'kvintillion'];
const currencies = {
  uzs: ["so'm", 'tiyin'],
  usd: ['dollar', 'sent'],
  eur: ['yevro', 'sent'],
  rub: ['rubl', 'kopek'],
};
const currencyNames = new Map([
  ["so'm", 'uzs'], ['sum', 'uzs'], ['$', 'usd'], ['dollar', 'usd'],
  ['€', 'eur'], ['yevro', 'eur'], ['evro', 'eur'], ['₽', 'rub'], ['rubl', 'rub'],
]);
const apostrophe = "['‘’ʻʼ′ʹ`]";
const apostrophes = new RegExp(apostrophe, 'g');
const space = '[ \\u00a0\\u202f]';
const sign = '[+−-]';
const prefix = '[$€₽]|UZS|USD|EUR|RUB';
const unit = `%|foiz|${prefix}|so${apostrophe}m|sum|dollar|yevro|evro|rubl`;
const number = String.raw`(?:\d{1,3}(?:${space}\d{3})+|\d+)(?:[.,]\d+)*|[.,]\d+`;

// Keep digits inside names, times, dates and versions from being read as separate amounts.
const amount = new RegExp(
  String.raw`(?<![\p{L}\p{N}_./@+-]|\d:)` +
  `(?<before>${sign})?(?:(?<prefix>${prefix})${space}*)?(?<after>${sign})?` +
  `(?<number>${number})` +
  `(?:${space}*(?<unit>${unit})(?<suffix>gacha|ning|dan|lik|lar|da|ga|ni|li)?)?` +
  String.raw`(?![\p{L}\p{N}_]|[.:/-]\d)`,
  'giu',
);

function readDigits(digits) {
  return Array.from(digits, digit => units[digit]).join(' ');
}

function cardinal(digits) {
  const significant = digits.replace(/^0+(?=\d)/, '');
  if (significant === '0') return units[0];
  if (significant.length > 3 * scales.length) return readDigits(significant);

  const groups = [];
  for (let end = significant.length, scale = 0; end > 0; end -= 3, scale++) {
    const group = Number(significant.slice(Math.max(0, end - 3), end));
    if (!group) continue;
    const hundreds = Math.floor(group / 100);
    const decades = Math.floor((group % 100) / 10);
    const ones = group % 10;
    const words = [];
    if (hundreds > 1) words.push(units[hundreds]);
    if (hundreds) words.push('yuz');
    if (decades) words.push(tens[decades]);
    if (ones && !(group === 1 && scale === 1)) words.push(units[ones]);
    if (scale) words.push(scales[scale]);
    groups.push(words.join(' '));
  }
  return groups.reverse().join(' ');
}

function numberParts(written, currency) {
  const value = written.replace(/[ \u00a0\u202f]/g, '');
  // For amounts, a single three-digit group is conventionally thousands.
  if (currency && /^[1-9]\d{0,2}[.,]\d{3}$/.test(value)) {
    return [value.replace(/[.,]/, ''), ''];
  }

  const parts = value.split(/[.,]/);
  if (parts.length <= 2) return [parts[0] || '0', parts[1] || ''];

  // Repeated separators indicate thousands. A different last separator introduces a fraction.
  const separators = value.match(/[.,]/g);
  const hasDecimal = separators.at(-1) !== separators[0];
  const fraction = hasDecimal ? parts.pop() : '';
  if (hasDecimal) separators.pop();
  if (separators.some(separator => separator !== separators[0])) return null;
  if (!/^[1-9]\d{0,2}$/.test(parts[0]) || parts.slice(1).some(group => group.length !== 3)) return null;
  return [parts.join(''), fraction];
}

function readAmount(match, ...captures) {
  const { before, prefix, after, number, unit, suffix = '' } = captures.at(-1);
  if (before && after) return match;

  const unitName = (unit || '').toLowerCase().replace(apostrophes, "'");
  const label = prefix?.toLowerCase() || unitName;
  const currency = currencies[currencyNames.get(label) ?? label];
  const [integer, fraction] = numberParts(number, currency) ?? [];
  if (!integer) return match;

  const percent = unitName === '%' || unitName === 'foiz';
  const whole = !currency && !percent && !fraction && /^0\d/.test(integer)
    ? readDigits(integer)
    : cardinal(integer);
  const decimals = fraction.replace(/0+$/, '');
  const sign = before || after;
  const spokenSign = sign ? (sign === '+' ? 'plyus ' : 'minus ') : '';

  if (currency && decimals.length <= 2) {
    const [major, minor] = currency;
    const cents = decimals ? ` ${cardinal(decimals.padEnd(2, '0'))} ${minor}` : '';
    return `${spokenSign}${whole} ${major}${cents}${suffix}`;
  }

  const spokenFraction = decimals.length >= 3 * scales.length
    ? ` vergul ${readDigits(decimals)}`
    : decimals && ` butun ${cardinal('1' + '0'.repeat(decimals.length))}dan ${cardinal(decimals)}`;
  const spokenUnit = currency?.[0] || (percent ? 'foiz' : '');
  return `${spokenSign}${whole}${spokenFraction}${spokenUnit ? ` ${spokenUnit}${suffix}` : ''}`;
}

export function normalizeTtsText(text) {
  return text.normalize('NFC')
    .replace(/[şŞçÇöÖğĞ]/g, letter => letters[letter])
    .replace(amount, readAmount);
}
