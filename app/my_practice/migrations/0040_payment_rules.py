"""Refuse a payment allocation that breaks a rule in the database (ADR-0016).

Triggers, because every rule compares an allocation with its transfer, its invoice or the
other allocations. They look only at a row that is new, moves or grows, and at a transfer
whose amount or practice changes, so older rows stay as they are. The previous release
checks the same rules before it writes, so it runs on the migrated database.
"""

from django.db import migrations

CREATE = """
CREATE FUNCTION my_practice_check_payment_allocation() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    transfer RECORD;
    bill RECORD;
    rule text;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.bank_transaction_id = OLD.bank_transaction_id
           AND NEW.invoice_id = OLD.invoice_id AND NEW.amount <= OLD.amount THEN
            RETURN NULL;
        END IF;
    END IF;
    -- Two requests for the same transfer or invoice wait for each other here; the second
    -- one then counts the first one's allocation in the sums below. First the transfer,
    -- then the invoice, as in utils/payment_allocation.py, or they could deadlock.
    SELECT amount, practice_id, client_id INTO transfer
        FROM my_practice_banktransaction WHERE id = NEW.bank_transaction_id FOR NO KEY UPDATE;
    SELECT total, practice_id, client_id INTO bill
        FROM my_practice_invoice WHERE id = NEW.invoice_id FOR NO KEY UPDATE;
    IF transfer.practice_id <> bill.practice_id THEN
        rule := 'paymentallocation_same_practice';
    ELSIF transfer.client_id <> bill.client_id THEN  -- never true without a client
        rule := 'paymentallocation_same_client';
    ELSIF (SELECT SUM(amount) FROM my_practice_paymentallocation
           WHERE bank_transaction_id = NEW.bank_transaction_id) > transfer.amount THEN
        rule := 'paymentallocation_within_transfer';
    ELSIF (SELECT SUM(amount) FROM my_practice_paymentallocation
           WHERE invoice_id = NEW.invoice_id) > bill.total THEN
        rule := 'paymentallocation_within_invoice';
    ELSE
        RETURN NULL;
    END IF;
    RAISE EXCEPTION '%: transfer %, invoice %', rule, NEW.bank_transaction_id, NEW.invoice_id
        USING ERRCODE = 'check_violation', CONSTRAINT = rule;
END;
$$;

CREATE TRIGGER paymentallocation_rules
AFTER INSERT OR UPDATE OF bank_transaction_id, invoice_id, amount
ON my_practice_paymentallocation
FOR EACH ROW EXECUTE FUNCTION my_practice_check_payment_allocation();

CREATE FUNCTION my_practice_check_transfer_change() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    rule text;
BEGIN
    IF NEW.amount < (SELECT SUM(amount) FROM my_practice_paymentallocation
                     WHERE bank_transaction_id = NEW.id) THEN
        rule := 'paymentallocation_within_transfer';
    ELSIF EXISTS (SELECT 1 FROM my_practice_paymentallocation allocation
                  JOIN my_practice_invoice invoice ON invoice.id = allocation.invoice_id
                  WHERE allocation.bank_transaction_id = NEW.id
                    AND invoice.practice_id <> NEW.practice_id) THEN
        rule := 'paymentallocation_same_practice';
    ELSE
        RETURN NULL;
    END IF;
    RAISE EXCEPTION '%: transfer %', rule, NEW.id
        USING ERRCODE = 'check_violation', CONSTRAINT = rule;
END;
$$;

CREATE TRIGGER banktransaction_keeps_payment_rules
AFTER UPDATE OF amount, practice_id ON my_practice_banktransaction
FOR EACH ROW WHEN (NEW.amount < OLD.amount OR NEW.practice_id <> OLD.practice_id)
EXECUTE FUNCTION my_practice_check_transfer_change();
"""

DROP = """
DROP TRIGGER banktransaction_keeps_payment_rules ON my_practice_banktransaction;
DROP FUNCTION my_practice_check_transfer_change();
DROP TRIGGER paymentallocation_rules ON my_practice_paymentallocation;
DROP FUNCTION my_practice_check_payment_allocation();
"""


class Migration(migrations.Migration):
    dependencies = [("my_practice", "0039_one_live_item_per_session")]

    operations = [migrations.RunSQL(CREATE, DROP)]
