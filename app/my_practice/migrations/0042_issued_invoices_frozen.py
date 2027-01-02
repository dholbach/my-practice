"""Refuse changes to what a client was sent in the database (ADR-0017, P-048 step 1).

The signals refuse the same, but QuerySet.update() and the bulk methods skip signals. The
fields and the ten years repeat LOCKED_INVOICE_FIELDS, LOCKED_SESSION_FIELDS and
INVOICE_RETENTION_YEARS in models/invoice.py; test_issued_invoice_frozen_in_database.py
fails when they drift apart.

The previous release refuses these changes before it writes, so it runs on the migrated
database. Only its sample-data seeding needs the switch it does not know.
"""

from django.db import migrations

CREATE = """
-- Set by allow_issued_invoice_writes() for sample data, tests and data migrations.
CREATE FUNCTION my_practice_issued_writes_allowed() RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT coalesce(current_setting('my_practice.allow_issued_writes', true), '') = 'on'
$$;

-- Invoice.is_protected: issued, and kept until the end of the tenth year after its date.
CREATE FUNCTION my_practice_is_protected(status text, invoice_date date) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT status <> 'draft'
       AND extract(year FROM current_date) <= extract(year FROM invoice_date) + 10
$$;

CREATE FUNCTION my_practice_refuse_frozen(rule text, what text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%: %', rule, what USING ERRCODE = 'check_violation', CONSTRAINT = rule;
END;
$$;

CREATE FUNCTION my_practice_keep_issued_invoice() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF my_practice_issued_writes_allowed() THEN
        RETURN NULL;
    END IF;
    IF TG_OP = 'DELETE' THEN
        IF my_practice_is_protected(OLD.status, OLD.invoice_date) THEN
            PERFORM my_practice_refuse_frozen('invoice_issued_is_frozen', 'invoice ' || OLD.id);
        END IF;
        RETURN NULL;
    END IF;
    IF OLD.status = 'cancelled' AND NEW.status <> 'cancelled' THEN
        PERFORM my_practice_refuse_frozen('invoice_cancelled_is_final', 'invoice ' || OLD.id);
    END IF;
    IF my_practice_is_protected(OLD.status, OLD.invoice_date) AND (
        NEW.status = 'draft'
        OR (NEW.invoice_number, NEW.client_id, NEW.practice_id, NEW.invoice_date,
            NEW.tax_rate, NEW.subtotal, NEW.tax_amount, NEW.total)
           IS DISTINCT FROM
           (OLD.invoice_number, OLD.client_id, OLD.practice_id, OLD.invoice_date,
            OLD.tax_rate, OLD.subtotal, OLD.tax_amount, OLD.total)
    ) THEN
        PERFORM my_practice_refuse_frozen('invoice_issued_is_frozen', 'invoice ' || OLD.id);
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER invoice_issued_is_frozen
AFTER UPDATE OR DELETE ON my_practice_invoice
FOR EACH ROW EXECUTE FUNCTION my_practice_keep_issued_invoice();

CREATE FUNCTION my_practice_keep_issued_items() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    bill RECORD;
BEGIN
    IF my_practice_issued_writes_allowed() THEN
        RETURN NULL;
    END IF;
    -- The lock waits for a request that is issuing the invoice right now, and then sees it
    -- issued. By primary key, so two requests can't deadlock here.
    FOR bill IN
        SELECT id, status, invoice_date FROM my_practice_invoice
        WHERE id IN (CASE WHEN TG_OP <> 'INSERT' THEN OLD.invoice_id END,
                     CASE WHEN TG_OP <> 'DELETE' THEN NEW.invoice_id END)
        ORDER BY id FOR NO KEY UPDATE
    LOOP
        IF my_practice_is_protected(bill.status, bill.invoice_date) THEN
            PERFORM my_practice_refuse_frozen(
                'invoice_issued_is_frozen', 'line of invoice ' || bill.id);
        END IF;
    END LOOP;
    RETURN NULL;
END;
$$;

CREATE TRIGGER invoiceitem_issued_is_frozen
AFTER INSERT OR UPDATE OR DELETE ON my_practice_invoiceitem
FOR EACH ROW EXECUTE FUNCTION my_practice_keep_issued_items();

-- Session.protected_invoice: an issued invoice shows the session's date and length. A
-- cancelled one only until its PDF is stored (ADR-0014).
CREATE FUNCTION my_practice_refuse_if_session_frozen(session bigint) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    bill RECORD;
BEGIN
    FOR bill IN
        SELECT id, status, invoice_date FROM my_practice_invoice
        WHERE id IN (SELECT invoice_id FROM my_practice_invoiceitem WHERE session_id = session)
        ORDER BY id FOR NO KEY UPDATE
    LOOP
        IF my_practice_is_protected(bill.status, bill.invoice_date) AND NOT (
            bill.status = 'cancelled'
            AND EXISTS (SELECT 1 FROM my_practice_issuedinvoicepdf WHERE invoice_id = bill.id)
        ) THEN
            PERFORM my_practice_refuse_frozen(
                'session_on_issued_invoice_is_frozen',
                'session ' || session || ' on invoice ' || bill.id);
        END IF;
    END LOOP;
END;
$$;

CREATE FUNCTION my_practice_keep_billed_session() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT my_practice_issued_writes_allowed() THEN
        PERFORM my_practice_refuse_if_session_frozen(NEW.id);
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER session_on_issued_invoice_is_frozen
AFTER UPDATE OF session_date, duration, client_id ON my_practice_session
FOR EACH ROW WHEN ((NEW.session_date, NEW.duration, NEW.client_id)
                   IS DISTINCT FROM (OLD.session_date, OLD.duration, OLD.client_id))
EXECUTE FUNCTION my_practice_keep_billed_session();

CREATE FUNCTION my_practice_keep_billed_gebueh_lines() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF my_practice_issued_writes_allowed() THEN
        RETURN NULL;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        PERFORM my_practice_refuse_if_session_frozen(OLD.session_id);
    END IF;
    IF TG_OP <> 'DELETE' THEN
        PERFORM my_practice_refuse_if_session_frozen(NEW.session_id);
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER gebueh_line_on_issued_invoice_is_frozen
AFTER INSERT OR UPDATE OR DELETE ON my_practice_leistungserfassung
FOR EACH ROW EXECUTE FUNCTION my_practice_keep_billed_gebueh_lines();

CREATE FUNCTION my_practice_keep_issued_pdf() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    -- Deleting an invoice after its retention deletes its PDF first, hence the date.
    IF NOT my_practice_issued_writes_allowed() AND (TG_OP = 'UPDATE' OR EXISTS (
        SELECT 1 FROM my_practice_invoice
        WHERE id = OLD.invoice_id AND my_practice_is_protected(status, invoice_date)
    )) THEN
        PERFORM my_practice_refuse_frozen(
            'issued_pdf_is_frozen', 'PDF of invoice ' || OLD.invoice_id);
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER issued_pdf_is_frozen
AFTER UPDATE OR DELETE ON my_practice_issuedinvoicepdf
FOR EACH ROW EXECUTE FUNCTION my_practice_keep_issued_pdf();
"""

DROP = """
DROP TRIGGER issued_pdf_is_frozen ON my_practice_issuedinvoicepdf;
DROP TRIGGER gebueh_line_on_issued_invoice_is_frozen ON my_practice_leistungserfassung;
DROP TRIGGER session_on_issued_invoice_is_frozen ON my_practice_session;
DROP TRIGGER invoiceitem_issued_is_frozen ON my_practice_invoiceitem;
DROP TRIGGER invoice_issued_is_frozen ON my_practice_invoice;
DROP FUNCTION my_practice_keep_issued_pdf();
DROP FUNCTION my_practice_keep_billed_gebueh_lines();
DROP FUNCTION my_practice_keep_billed_session();
DROP FUNCTION my_practice_refuse_if_session_frozen(bigint);
DROP FUNCTION my_practice_keep_issued_items();
DROP FUNCTION my_practice_keep_issued_invoice();
DROP FUNCTION my_practice_refuse_frozen(text, text);
DROP FUNCTION my_practice_is_protected(text, date);
DROP FUNCTION my_practice_issued_writes_allowed();
"""


class Migration(migrations.Migration):
    dependencies = [("my_practice", "0041_time_off_notice")]

    operations = [migrations.RunSQL(CREATE, DROP)]
