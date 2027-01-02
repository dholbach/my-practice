"""The history of issued invoices, written by triggers (ADR-0018, P-048 step 2).

Triggers, so that QuerySet.update() and the bulk methods are recorded too. Nothing is made
up for invoices issued before: their history starts with the next change.

Under the previous release the triggers keep recording. It can't delete an invoice or a
client that has entries, as it does not know the table; the database refuses.
"""

import django.db.models.deletion
import django.utils.timezone
import my_practice.models.invoice_event
from django.db import migrations, models


CREATE = """
-- The signed-in user (DatabaseActorMiddleware); commands and jobs have none.
CREATE FUNCTION my_practice_record_invoice_event(
    invoice bigint, client bigint, invoice_number text, action text, old_value text, new_value text
) RETURNS void
LANGUAGE sql AS $$
    INSERT INTO my_practice_invoiceevent
        (invoice_id, client_id, invoice_number, at, actor, action, old, new)
    VALUES (invoice, client, invoice_number, clock_timestamp(),
            coalesce(nullif(current_setting('my_practice.actor', true), ''), 'system'),
            action, coalesce(old_value, ''), coalesce(new_value, ''))
$$;

CREATE FUNCTION my_practice_record_invoice_change() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    paid_before date;
BEGIN
    IF my_practice_issued_writes_allowed() THEN
        RETURN NULL;
    END IF;
    IF TG_OP = 'DELETE' THEN
        -- An issued one is only deleted after its retention, and its history with it.
        IF OLD.status = 'draft' THEN
            PERFORM my_practice_record_invoice_event(
                NULL, OLD.client_id, OLD.invoice_number, 'draft_deleted', NULL, NULL);
        END IF;
        RETURN NULL;
    END IF;
    IF NEW.status = 'draft' THEN
        RETURN NULL;
    END IF;
    IF TG_OP = 'INSERT' THEN
        PERFORM my_practice_record_invoice_event(
            NEW.id, NEW.client_id, NEW.invoice_number, 'issued', NULL, NEW.status);
    ELSE
        IF OLD.status = 'draft' THEN
            PERFORM my_practice_record_invoice_event(
                NEW.id, NEW.client_id, NEW.invoice_number, 'issued', NULL, NEW.status);
        ELSE
            paid_before := OLD.paid_date;
            IF NEW.status <> OLD.status THEN
                PERFORM my_practice_record_invoice_event(
                    NEW.id, NEW.client_id, NEW.invoice_number, 'status', OLD.status, NEW.status);
            END IF;
            IF NEW.notes <> OLD.notes THEN
                PERFORM my_practice_record_invoice_event(
                    NEW.id, NEW.client_id, NEW.invoice_number, 'notes', NULL, NULL);
            END IF;
        END IF;
    END IF;
    IF NEW.paid_date IS DISTINCT FROM paid_before THEN
        PERFORM my_practice_record_invoice_event(
            NEW.id, NEW.client_id, NEW.invoice_number, 'paid_date',
            to_char(paid_before, 'YYYY-MM-DD'), to_char(NEW.paid_date, 'YYYY-MM-DD'));
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER invoice_history
AFTER INSERT OR UPDATE OR DELETE ON my_practice_invoice
FOR EACH ROW EXECUTE FUNCTION my_practice_record_invoice_change();

CREATE FUNCTION my_practice_record_payment_change() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    amount_before numeric;
    amount_after numeric;
BEGIN
    IF my_practice_issued_writes_allowed() THEN
        RETURN NULL;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        amount_before := OLD.amount;
    END IF;
    IF TG_OP <> 'DELETE' THEN
        amount_after := NEW.amount;
    END IF;
    IF amount_after IS DISTINCT FROM amount_before THEN
        PERFORM my_practice_record_invoice_event(
            id, client_id, invoice_number, 'payment', amount_before::text, amount_after::text)
        FROM my_practice_invoice
        WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.invoice_id ELSE NEW.invoice_id END;
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER invoice_history
AFTER INSERT OR UPDATE OR DELETE ON my_practice_paymentallocation
FOR EACH ROW EXECUTE FUNCTION my_practice_record_payment_change();

CREATE FUNCTION my_practice_keep_invoice_history() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF my_practice_issued_writes_allowed() THEN
        RETURN NULL;
    END IF;
    IF TG_OP = 'DELETE' AND (
        NOT EXISTS (SELECT 1 FROM my_practice_client WHERE id = OLD.client_id)
        OR CASE WHEN OLD.invoice_id IS NULL
                THEN OLD.at < now() - interval '10 years'
                ELSE NOT EXISTS (SELECT 1 FROM my_practice_invoice WHERE id = OLD.invoice_id)
           END
    ) THEN
        RETURN NULL;
    END IF;
    PERFORM my_practice_refuse_frozen('invoice_history_is_append_only', 'entry ' || OLD.id);
    RETURN NULL;
END;
$$;

CREATE TRIGGER invoice_history_is_not_changed
AFTER UPDATE ON my_practice_invoiceevent
FOR EACH ROW EXECUTE FUNCTION my_practice_keep_invoice_history();

-- At the commit, because Django deletes the entries before their invoice or client.
CREATE CONSTRAINT TRIGGER invoice_history_is_not_deleted
AFTER DELETE ON my_practice_invoiceevent
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION my_practice_keep_invoice_history();
"""

DROP = """
DROP TRIGGER invoice_history_is_not_deleted ON my_practice_invoiceevent;
DROP TRIGGER invoice_history_is_not_changed ON my_practice_invoiceevent;
DROP TRIGGER invoice_history ON my_practice_paymentallocation;
DROP TRIGGER invoice_history ON my_practice_invoice;
DROP FUNCTION my_practice_keep_invoice_history();
DROP FUNCTION my_practice_record_payment_change();
DROP FUNCTION my_practice_record_invoice_change();
DROP FUNCTION my_practice_record_invoice_event(bigint, bigint, text, text, text, text);
"""


class Migration(migrations.Migration):

    dependencies = [
        ('my_practice', '0042_issued_invoices_frozen'),
    ]

    operations = [
        migrations.CreateModel(
            name='InvoiceEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('invoice_number', models.CharField(max_length=20, verbose_name='Invoice number')),
                ('at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='Date')),
                ('actor', models.CharField(default='system', max_length=150, verbose_name='User')),
                ('action', models.CharField(choices=[(my_practice.models.invoice_event.InvoiceEvent.Action['ISSUED'], 'Issued'), (my_practice.models.invoice_event.InvoiceEvent.Action['STATUS'], 'Status changed'), (my_practice.models.invoice_event.InvoiceEvent.Action['PAID_DATE'], 'Payment date changed'), (my_practice.models.invoice_event.InvoiceEvent.Action['PAYMENT'], 'Payment applied or removed'), (my_practice.models.invoice_event.InvoiceEvent.Action['NOTES'], 'Notes changed'), (my_practice.models.invoice_event.InvoiceEvent.Action['EMAILED'], 'Sent by email'), (my_practice.models.invoice_event.InvoiceEvent.Action['DRAFT_DELETED'], 'Draft deleted')], max_length=20, verbose_name='Action')),
                ('old', models.CharField(blank=True, max_length=20, verbose_name='Before')),
                ('new', models.CharField(blank=True, max_length=20, verbose_name='After')),
                ('client', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='invoice_events', to='my_practice.client', verbose_name='Client')),
                ('invoice', models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name='events', to='my_practice.invoice', verbose_name='Invoice')),
            ],
            options={
                'verbose_name': 'Invoice history entry',
                'verbose_name_plural': 'Invoice history',
                'ordering': ['-at', '-pk'],
            },
        ),
        migrations.RunSQL(CREATE, DROP),
    ]
