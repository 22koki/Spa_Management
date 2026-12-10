import React, { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { apiErrorMessage, confirmPayment, createPayment, getBookings, getPayments, reviewPayment } from "../api/api";
import { formatMoney, useBusiness } from "../context/BusinessContext";
import "./Payments.css";

const options = [
  { value: "mpesa_stk", label: "M-PESA prompt", help: "Receive an STK prompt on your phone" },
  { value: "mpesa_till", label: "Paid via Till", help: "Submit your M-PESA transaction code" },
  { value: "card", label: "Card", help: "Continue to secure Flutterwave checkout" },
  { value: "cash", label: "Cash", help: "Pay and confirm at reception" },
];

export default function Payments({ user }) {
  const { business } = useBusiness();
  const [searchParams] = useSearchParams();
  const [payments, setPayments] = useState([]);
  const [bookings, setBookings] = useState([]);
  const [booking, setBooking] = useState(searchParams.get("booking") || "");
  const [method, setMethod] = useState("");
  const [paymentType, setPaymentType] = useState("full");
  const [tip, setTip] = useState("0");
  const [phone, setPhone] = useState("");
  const [reference, setReference] = useState("");
  const [message, setMessage] = useState("");
  const [confirming, setConfirming] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [loading, setLoading] = useState(true);
  const [review, setReview] = useState(null);
  const [reviewReason, setReviewReason] = useState("");
  const [refundReference, setRefundReference] = useState("");
  const isClient = user?.role === "client";
  const canRefund = user?.is_staff || ["owner", "manager", "admin"].includes(user?.role);
  const canRecord = user?.is_staff || ["owner", "manager", "admin", "receptionist"].includes(user?.role);

  const availableMethods = useMemo(
    () => options.filter(option => business.payment_methods?.[option.value]
      && (isClient || ["cash", "mpesa_till"].includes(option.value))),
    [business.payment_methods, isClient],
  );

  useEffect(() => {
    if (!availableMethods.some(option => option.value === method)) {
      setMethod(availableMethods[0]?.value || "");
    }
  }, [availableMethods, method]);

  const load = async () => {
    try {
      const [paymentResponse, bookingResponse] = await Promise.all([getPayments(), getBookings()]);
      setPayments(paymentResponse.data);
      setBookings(bookingResponse.data);
    } catch {
      setMessage("Payments could not be loaded. Please refresh and try again.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const processing = payments.some(payment => payment.status === "processing");
  useEffect(() => {
    if (!processing) return;
    const timer = window.setInterval(load, 10000);
    return () => window.clearInterval(timer);
  }, [processing]);

  const payableBookings = bookings.filter(item => item.checkout?.booking === item.id
    && item.checkout.billable && !item.checkout.settled && !item.checkout.processing);
  const selectedBooking = payableBookings.find(item => String(item.id) === String(booking));
  const checkout = selectedBooking?.checkout;
  const kind = checkout?.has_deposit ? "balance" : Number(checkout?.deposit) > 0 ? paymentType : "full";
  const subtotal = checkout ? Number(kind === "deposit" ? checkout.deposit : checkout.balance) : 0;
  const taxable = kind === "balance" ? Number(checkout?.total || 0) : subtotal;
  const estimatedTax = Math.max(0, Math.round(taxable * Number(business.tax_percent || 0)) / 100 - Number(checkout?.paid_tax || 0));
  const estimatedTotal = subtotal + estimatedTax + Number(tip || 0);

  const submit = async event => {
    event.preventDefault();
    setSubmitting(true);
    setMessage("");
    try {
      const response = await createPayment({
        booking,
        method,
        payment_type: kind,
        tip: tip || 0,
        phone_number: phone,
        customer_reference: reference,
      });
      if (response.data.checkout_url) {
        window.location.href = response.data.checkout_url;
        return;
      }
      setMessage(response.data.message || "Payment submitted successfully.");
      setPaymentType("full");
      setReference("");
      await load();
    } catch (error) {
      const data = error.response?.data;
      setMessage(data ? Object.values(data).flat().join(" ") : "Payment could not be recorded.");
    } finally {
      setSubmitting(false);
    }
  };

  const confirm = async payment => {
    setConfirming(payment.id);
    setMessage("");
    try {
      await confirmPayment(payment.id, payment.customer_reference || "");
      setMessage(`Payment #${payment.id} confirmed. The receipt is now available.`);
      await load();
    } catch (error) {
      setMessage(error.response?.data?.detail || "Payment could not be confirmed.");
    } finally {
      setConfirming(null);
    }
  };

  const openReview = (payment, action) => {
    setReview({ payment, action });
    setReviewReason("");
    setRefundReference("");
  };

  const saveReview = async event => {
    event.preventDefault();
    setConfirming(review.payment.id);
    try {
      await reviewPayment(review.payment.id, review.action, reviewReason, refundReference || undefined);
      setMessage(review.action === "refund" ? "Refund recorded." : "Entry rejected. The booking can be paid again.");
      setReview(null);
      await load();
    } catch (error) {
      setMessage(apiErrorMessage(error, "Payment review could not be saved."));
    } finally {
      setConfirming(null);
    }
  };

  const submitLabel = method === "mpesa_stk"
    ? "Send M-PESA prompt"
    : method === "card"
      ? "Continue to card payment"
      : "Submit for staff verification";

  return <div className="page">
    <div className="page-header"><div><span className="eyebrow">SIMPLE & SECURE</span><h1>Payments</h1></div><button type="button" className="gold-button" onClick={load}>Refresh status</button></div>
    {message && <p className="message" role="status">{message}</p>}
    <div className="payment-layout">
      {(isClient || canRecord) && <form className="panel booking-form" onSubmit={submit}>
        <h2>{isClient ? "Complete a payment" : "Record a reception payment"}</h2>
        <p className="muted">{isClient ? "Final totals are calculated by the server." : "Record a cash or M-PESA Till payment, then verify it in payment history."}</p>
        <div className="field"><label>Booking</label><select value={booking} onChange={event => setBooking(event.target.value)} required><option value="">Select booking</option>{payableBookings.map(item => <option key={item.id} value={item.id}>#{item.id} · {item.checkout.services.join(" + ")} · {item.date}</option>)}</select></div>
        {checkout?.has_deposit && <p className="verification-note">
          Deposit confirmed. The remaining service balance is {formatMoney(checkout.balance, business.currency)} before any remaining tax.
        </p>}
        {checkout && !checkout.has_deposit && Number(checkout.deposit) > 0 && <div className="payment-type-row">
          <label><input type="radio" name="paymentType" value="deposit" checked={kind === "deposit"} onChange={event => setPaymentType(event.target.value)}/>
            Deposit ({formatMoney(checkout.deposit, business.currency)})</label>
          <label><input type="radio" name="paymentType" value="full" checked={kind === "full"} onChange={event => setPaymentType(event.target.value)}/>
            Full payment</label>
        </div>}
        <div className="payment-methods">{availableMethods.map(option => <label className={method === option.value ? "selected" : ""} key={option.value}><input type="radio" name="method" value={option.value} checked={method === option.value} onChange={event => setMethod(event.target.value)}/><b>{option.label}</b><small>{option.help}</small></label>)}</div>
        {!availableMethods.length && <p className="message">No payment method is configured. Please contact reception.</p>}
        {method === "mpesa_stk" && <div className="field"><label>M-PESA phone number</label><input placeholder="07XX XXX XXX" value={phone} onChange={event => setPhone(event.target.value)} required/></div>}
        {method === "mpesa_till" && <div className="field"><p>{business.mpesa_till_number
          ? `M-PESA → Lipa na M-PESA → Buy Goods → Till ${business.mpesa_till_number}`
          : "Ask reception for the business Till number before sending payment."}</p><label>M-PESA transaction code</label><input placeholder="e.g. TKA12ABC34" value={reference} onChange={event => setReference(event.target.value.toUpperCase())} required/></div>}
        <div className="field"><label>Tip (optional)</label><input type="number" min="0" step="1" value={tip} onChange={event => setTip(event.target.value)}/></div>
        {selectedBooking && <div className="payment-summary">
          <span>Visit total before tax <b>{formatMoney(checkout.total, business.currency)}</b></span>
          <span>Paid toward services <b>{formatMoney(checkout.paid_subtotal, business.currency)}</b></span>
          <span>Balance before tax <b>{formatMoney(checkout.balance, business.currency)}</b></span>
          <span>This payment subtotal <b>{formatMoney(subtotal, business.currency)}</b></span><span>Tax <b>{formatMoney(estimatedTax, business.currency)}</b></span><strong>Pay now <b>{formatMoney(estimatedTotal, business.currency)}</b></strong></div>}
        <button className="submit-button" disabled={submitting || !method || !selectedBooking}>{submitting ? "Submitting…" : submitLabel}</button>
        {(method === "cash" || method === "mpesa_till") && <small className="verification-note">This remains pending until reception verifies the payment.</small>}
      </form>}
      <section><h2>Payment history</h2>
        {review && <form className="panel booking-form" onSubmit={saveReview}>
          <h3>{review.action === "refund" ? "Record a full refund" : "Reject payment entry"} #{review.payment.id}</h3>
          {review.action === "refund" && <p>Refund the customer through the original payment channel first, then record the completed refund here.</p>}
          <label>Reason<input required maxLength={500} value={reviewReason} onChange={event => setReviewReason(event.target.value)}/></label>
          {review.action === "refund" && <label>Refund reference<input required maxLength={120} value={refundReference} onChange={event => setRefundReference(event.target.value)}/></label>}
          <button className="submit-button" disabled={confirming === review.payment.id} type="submit">Save review</button>
          <button type="button" onClick={() => setReview(null)}>Close</button>
        </form>}
        {loading && <p role="status">Loading payments…</p>}
        <ul className="data-list">{payments.map(payment => <li className="data-card" key={payment.id}><div><b>{payment.receipt_number || `Payment #${payment.id}`}</b><p>Booking #{payment.booking} · {payment.payment_type} · {payment.method.replaceAll("_", " ").toUpperCase()} · <span className={`payment-status ${payment.status}`}>{payment.status}</span></p></div><div className="payment-actions"><strong>{formatMoney(payment.amount, business.currency)}</strong>{payment.can_confirm && <button className="verify-button" disabled={confirming === payment.id} onClick={() => confirm(payment)}>{confirming === payment.id ? "Confirming…" : "Mark as paid"}</button>}{payment.can_confirm && <button type="button" onClick={() => openReview(payment, "reject")}>Reject entry</button>}
        {canRefund && payment.status === "paid" && <button type="button" onClick={() => openReview(payment, "refund")}>Record refund</button>}
        {["paid", "refunded"].includes(payment.status) && <Link className="receipt-link" to={`/dashboard/receipts/${payment.id}`}>Receipt</Link>}{payment.status === "processing" && <small>Waiting for provider confirmation</small>}
        {payment.status === "failed" && <><small>{payment.review_reason || "Payment did not complete."}</small>
          <Link to={`/dashboard/payments?booking=${payment.booking}`} onClick={() => setBooking(String(payment.booking))}>Choose payment again</Link></>}
        {isClient && payment.status === "pending" && <small>Awaiting staff verification</small>}</div></li>)}</ul>{!loading && payments.length === 0 && <div className="panel empty">No payments recorded yet.</div>}</section>
    </div>
  </div>;
}
