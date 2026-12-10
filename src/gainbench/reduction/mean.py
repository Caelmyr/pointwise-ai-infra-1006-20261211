from .contracts import HeadReport, Totals


def nearest_even(numerator, denominator):
    if denominator <= 0:
        raise ValueError('gain needs positive total weight')
    sign = -1 if numerator < 0 else 1
    quotient, remainder = divmod(abs(numerator), denominator)
    if remainder * 2 > denominator or remainder * 2 == denominator and quotient % 2:
        quotient += 1
    return sign * quotient


def fragment_totals(fragment):
    numerator = denominator = live = 0
    for slot in fragment.slots:
        if slot.live:
            numerator += slot.value * slot.weight
            denominator += slot.weight
            live += 1
    return Totals(numerator, denominator, live)


class HeadFold:
    def __init__(self, spec):
        self.spec = spec
        self.seen = set()
        self.totals = Totals()
        self.shipments = {}

    def take(self, fragment):
        if fragment.head != self.spec.code:
            raise ValueError('fragment assigned to wrong head')
        old = self.shipments.get(fragment.shipment)
        if old == fragment.digest:
            return False
        if old is not None:
            raise ValueError('conflicting shipment')
        self.shipments[fragment.shipment] = fragment.digest
        self.seen.add(fragment.part)
        self.totals = self.totals.merge(fragment_totals(fragment))
        return True

    def report(self):
        missing = tuple(part for part in range(self.spec.parts) if part not in self.seen)
        if missing:
            return self.unavailable('missing-fragments', missing)
        if self.totals.live < self.spec.min_live:
            return self.unavailable('insufficient-samples', ())
        rounded = nearest_even(self.totals.numerator, self.totals.denominator)
        gain = min(self.spec.maximum, max(self.spec.minimum, rounded))
        return HeadReport(self.spec.code, 'ready', gain, (), self.totals, gain != rounded)

    def unavailable(self, reason, missing):
        return HeadReport(self.spec.code, reason, None, missing, self.totals, False)