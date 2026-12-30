"""For the end-to-end tests: values of flights that come from their labels."""

import visualizair as vz

plugin = vz.Plugin(id="labelled", api=1, title="Labelled")


@plugin.flight_attributes(id="training", title="For training", labels=True)
def training(ctx: vz.Context) -> vz.Table:
    """The flights that a model may learn from."""
    ctx.attributes("labels.rules-at-day.flight-rules", name="rules")
    return ctx.table("used", "SELECT flight_id, 'yes' AS use FROM rules WHERE value IS NOT NULL").describe(
        "Used", use=vz.Column("Use")
    )
