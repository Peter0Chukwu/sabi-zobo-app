(() => {
  function start() {
    const price = document.getElementById('id_price');
    const cost = document.getElementById('id_cost_price');
    if (!price || !cost) return;
    const ids = ['margin', 'company', 'vendor', 'buyer', 'referral', 'no-referrer'];
    // Integer kobo and half-even rounding match the server's Decimal policy.
    const round = (numerator, denominator) => {
      const whole = numerator / denominator;
      const remainder = numerator % denominator;
      return whole + (remainder * 2n > denominator ||
        (remainder * 2n === denominator && whole % 2n === 1n) ? 1n : 0n);
    };
    const kobo = value => {
      if (!/^\d+(\.\d{1,2})?$/.test(value.trim())) return null;
      const [whole, fraction = ''] = value.trim().split('.');
      return BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0'));
    };
    const money = value => `₦${value / 100n}.${String(value % 100n).padStart(2, '0')}`;
    function update() {
      const selling = kobo(price.value), production = kobo(cost.value);
      const error = document.getElementById('reward-error');
      if (selling === null || production === null || selling <= 0n || production > selling) {
        error.textContent = 'Enter a positive selling price and a nonnegative cost no greater than the selling price.';
        ids.forEach(id => { document.getElementById(`reward-${id}`).textContent = '—'; });
        return;
      }
      error.textContent = '';
      const margin = selling - production;
      const pool = round(margin, 3n), vendor = pool;
      const buyer = round(pool * 70n, 100n), referral = pool - buyer;
      const company = margin - vendor - buyer - referral;
      [margin, company, vendor, buyer, referral, company + referral].forEach((value, i) => {
        document.getElementById(`reward-${ids[i]}`).textContent = money(value);
      });
    }
    price.addEventListener('input', update);
    cost.addEventListener('input', update);
    update();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
