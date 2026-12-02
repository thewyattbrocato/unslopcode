const BASE_BY_COUNTRY = { US: 5, CA: 5, MX: 8 };
const OTHER_COUNTRY = 15;

function speedCost(order) {
  if (order.express) return order.weight > 10 ? 30 : 20;
  return order.priority ? 20 : 0;
}

function itemCost(items) {
  if (items >= 10) return 6;
  return items > 5 ? 3 : 0;
}

export function shippingCost(order) {
  if (order.coupon === "FREESHIP" && order.total > 50) return 0;
  const base = BASE_BY_COUNTRY[order.country] ?? OTHER_COUNTRY;
  const handling = order.fragile && !order.insured ? 12 : 0;
  const discount = order.member && order.total > 100 ? 5 : 0;
  const cost = base + speedCost(order) + itemCost(order.items) + handling - discount;
  return order.giftWrap ? cost + 4 : cost;
}
