"""Refuse a second live invoice line for a session in the database (ADR-0015).

A trigger, because a unique constraint can't see whether the line's invoice is cancelled.
It looks only at a line that is new or moves to another session or invoice, so lines that
already share a session stay as they are. The previous release never adds such a line on
purpose, so it runs on the migrated database.
"""

from django.db import migrations

CREATE = """
CREATE FUNCTION my_practice_one_live_item_per_session() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.session_id IS NOT DISTINCT FROM OLD.session_id
           AND NEW.invoice_id = OLD.invoice_id THEN
            RETURN NULL;
        END IF;
    END IF;
    -- Two transactions billing the same session wait for each other here; the second
    -- one then sees the first one's line in the check below.
    PERFORM 1 FROM my_practice_session WHERE id = NEW.session_id FOR NO KEY UPDATE;
    IF EXISTS (SELECT 1 FROM my_practice_invoice
               WHERE id = NEW.invoice_id AND status <> 'cancelled')
       AND EXISTS (SELECT 1 FROM my_practice_invoiceitem item
                   JOIN my_practice_invoice invoice ON invoice.id = item.invoice_id
                   WHERE item.session_id = NEW.session_id AND item.id <> NEW.id
                     AND invoice.status <> 'cancelled') THEN
        RAISE EXCEPTION 'invoiceitem_one_live_per_session: session % is already on a live invoice',
            NEW.session_id
            USING ERRCODE = 'unique_violation',
                  CONSTRAINT = 'invoiceitem_one_live_per_session';
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER invoiceitem_one_live_per_session
AFTER INSERT OR UPDATE OF session_id, invoice_id ON my_practice_invoiceitem
FOR EACH ROW WHEN (NEW.session_id IS NOT NULL)
EXECUTE FUNCTION my_practice_one_live_item_per_session();
"""

DROP = """
DROP TRIGGER invoiceitem_one_live_per_session ON my_practice_invoiceitem;
DROP FUNCTION my_practice_one_live_item_per_session();
"""


class Migration(migrations.Migration):
    dependencies = [("my_practice", "0038_calendar_notice_task_types")]

    operations = [migrations.RunSQL(CREATE, DROP)]
