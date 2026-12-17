// Opens Razorpay Checkout. The server verifies every result before recording money.
const box = document.getElementById('checkout');
const button = box.querySelector('button');
button.addEventListener('click', () => {
  if (!window.Razorpay) {
    document.getElementById('pay-error').hidden = false;
    return;
  }
  const checkout = new window.Razorpay({
    key: box.dataset.key, order_id: box.dataset.order, amount: box.dataset.amount, currency: 'INR',
    name: 'Spantanz Public School', description: box.dataset.description, theme: {color: '#10244d'},
    handler(result) {
      const form = document.getElementById('pay-result');
      for (const name of ['razorpay_order_id', 'razorpay_payment_id', 'razorpay_signature']) form.elements[name].value = result[name];
      form.submit();
    },
  });
  checkout.open();
});
