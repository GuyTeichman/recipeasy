- A variant's patch can set its own yield and extra yields (patch format v2, #287). A recipe line choosing that
  variant, or switched to it, takes its amount against the variant's own yield (12 cupcakes of a variant making 24 are
  half a batch, not two thirds of the base's 18), and the variant scales to a target yield by its own. A change that
  would strand such a line, or a base edit that would break the variant's own yields, is refused, naming it. For now
  only the API sets them; the variant editor follows, and keeps a variant's own yields when it saves.
