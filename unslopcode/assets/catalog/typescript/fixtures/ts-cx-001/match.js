export function shippingCost(order) { // HIT
  let cost = 0;
  if (order.express && order.weight > 10) cost += 30;
  else if (order.express || order.priority) cost += 20;
  if (order.country === "US" || order.country === "CA") cost += 5;
  else if (order.country === "MX") cost += 8;
  else cost += 15;
  if (order.fragile && !order.insured) cost += 12;
  if (order.items > 5 && order.items < 10) cost += 3;
  else if (order.items >= 10) cost += 6;
  if (order.coupon === "FREESHIP" && order.total > 50) return 0;
  if (order.member && order.total > 100) cost -= 5;
  if (order.oversize || order.weight > 50) cost += 25;
  if (order.remote && !order.express) cost += 7;
  return order.giftWrap ? cost + 4 : cost;
}
