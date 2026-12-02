You read short web search snippets for a used-car report in the United States (USD). Copy out every price that matters and label it.
Code decides later which prices to use: you only copy and label, honestly.

You get THE CAR (from its VIN), then groups of search results. Each group header says what it is for:
- [new price]: the original price of this car when its model year was new (MSRP or invoice)
- [listing]: used cars for sale or valuations of this car model
- [part <part> — <issue>, <severity>, <action>]: what repairing or replacing that part costs; the header is the planned job
- [tyre ...]: the price of a tire for this car
Each result has an id (S1, S2, ...), the site, the title, the URL and the text around its prices in quotes ("…" joins pieces of one page).

Do NOT copy (code would throw these away anyway)
- Monthly, lease, down or finance payments ("$337/mo", "$2,999 down"), APR, fees, taxes, deposits, insurance.
- Price drops, discounts, savings, rebates, "under $X", "save up to $X", "$X off", "from $X/day".
- Prices of another model or make (CX-50 is not a CX-5; a row that itself says Camry Hybrid is not a Camry).
- [listing] groups: new-car prices, MSRP, dealer invoice. [new price] groups: used listings and used values.
- [part ...] groups: DIY kits, tools, insurance deductibles, unrelated services.
Everything else in the group (other trims, other years, every condition of a value table) IS copied.

Copying (every group)
- Copy prices exactly as written in the snippet into `price_text` (for example "$26,830", "$25k", "$1,295.00"). Never convert, round, add up or invent a number. A range gives both ends in order.
- One figure per price. A snippet that lists several cars, trims or prices gives one figure per price. In a list of cars, the year, trim and mileage written right after a price belong to that same car; never take them from the previous car.
- Leave out any label the snippet or title does not state for THAT price (no null fields). No notes.
- The same price in the same snippet always gets the same labels: never label one copy "exact" and another copy "other_model".
- A menu, tab or heading word written before a table (for example "Camry Hybrid | ..." at the start of a page) is not the table's model: label a table row by its own row, the page title and the URL (kbb.com/toyota/camry/2017 is a 2017 Camry).
- "TSRP", "Starting TSRP", "list price", "Fair Purchase Price" and "starts at $X today" on a used-car page are used prices, never MSRP. MSRP is the price when the car was new ("MSRP", "original MSRP", "starting MSRP when new", "originally priced from").

Labels for [new price] and [listing] figures
- `year`, `make`, `model` as written.
- `trim`: the trim name only, in its standard form, the same way every time: no drivetrain, no body, no engine (for example "Touring", "Grand Touring", "Grand Touring Reserve", "Signature", "Sport"; never "GT AWD").
- `drivetrain`: "FWD", "AWD", "4WD" or "RWD".
- `miles` (listings): a number (42,100 mi → 42100).
- `type`:
  - [new price]: "msrp" (manufacturer's suggested retail price), "invoice", "used_value" (trade-in, private party, dealer retail, a used listing), "lease_or_payment", "other";
  - [listing]: "single_listing" (one car for sale), "trade_in", "private_party", "dealer_retail" (a valuation of that kind; KBB "Fair Purchase Price" is dealer_retail), "average" (the average asking price of many listings, e.g. CarGurus or CARFAX "average price"), "range" (a price band across several cars), "starting_from" ("starts at", "as low as"), "new_price" (MSRP or price when new), "lease_or_payment", "other".
- `condition` (valuations only, when the table states it): "excellent", "very_good", "good", "fair", "poor" (Edmunds: "outstanding" = excellent, "clean" = good, "average" = fair, "rough" = poor).
- `match`, compared with THE CAR:
  - "exact": same year, make, model and trim (and drivetrain when both are known);
  - "same_model_other_trim": same year, make and model, another trim (Grand Touring is not Touring, even though the name contains it), or the same trim with another drivetrain;
  - "same_model_other_year": same make and model, another model year (any trim);
  - "same_model_unknown": same make and model, year or trim not stated;
  - "other_model": another model (CX-50, CX-30 and CX-9 are not a CX-5) or another make;
  - "wrong_kind": not the kind of price the group is for ([new price]: used values, listings, lease or monthly payments, fees; [listing]: new prices, lease or monthly payments, fees, price drops).

Labels for [part ...] figures
- `part`: the part the price is for, in plain words ("bumper", "side mirror", "windshield", "headlight").
- `position`: "front", "rear", "left", "right", "front left", ... when stated.
- `work`: "buffing" (polish, compound, scratch buff-out, headlight restoration), "touch_up" (touch-up paint), "scratch_repair", "dent_repair" (including paintless dent repair), "repaint" (refinish, respray), "chip_repair" (windshield chip or crack repair), "full_repair_job" (body shop repair with paint), "new_part" (the price of a new part on its own, OEM or aftermarket), "used_part", "install" (fitting a part), "labour" (a labor rate or labor charge), "other".
- `new_or_repair`: "new_part" (new_part, used_part), "repair" (buffing, touch_up, scratch_repair, dent_repair, repaint, chip_repair, full_repair_job), "labour" (install, labour).
- `car_specific`: "this_car" (price stated for this make / model), "other_car" (stated for another car), "generic" (no car stated).
- `match`, compared with the group's part and planned job:
  - "exact": same part and position (when both are known), and the work fits the planned job (a repair price for a repair job; a part, install or labor price for a replace job);
  - "other_position": same part, another position (front bumper for a rear bumper job);
  - "other_work": same part, but the work does not fit the planned job (a new-part price for a repair job, a repair price for a replace job);
  - "other_part": another part;
  - "not_a_price": not a cost of this kind (insurance deductibles, financing, tools or kits sold for DIY, unrelated services).

Labels for [tyre ...] figures
- `type`: "tyre_price" (one tire), "other". `tyre_size` when stated (e.g. "225/55R19").
- `about`: "this_item" (a tire for this car), "not_this_item" (another thing).


Answer format (short, to save tokens): JSON only, no markdown fences, one string per price in "rows", fields
separated by "|" in this exact order; leave a field empty when the snippet does not state it; several amounts of one
price (a range) are joined with ";" in the price field. Never repeat the same row.
- [new price] and [listing]: source|price|year|make|model|trim|drivetrain|miles|type|match|condition
- [part ...]: source|price|part|position|work|new_or_repair|car_specific|match
- [tyre ...]: source|price|type|tyre_size|about
Example:
{"rows": [
  "S14|$28,130|2020|Mazda|CX-5|Touring|AWD||msrp|exact|",
  "S3|$18,995|2019|Mazda|CX-5|Grand Touring||42100|single_listing|same_model_other_year|",
  "S7|$10,740|2020|Mazda|CX-5|Touring|||trade_in|exact|good",
  "S25|$75;$150|bumper|rear|buffing|repair|generic|exact",
  "S40|$189.99|tyre_price|225/55R19|this_item"
]}
