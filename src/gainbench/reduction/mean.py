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
    """Fold one head's current-generation fragments by physical address.

    A physical sampling position is identified by ``(part, slot index)`` inside
    the head (head and generation are fixed by the fold/inspection scope).
    Transport/shipment numbers only describe uploads: every live slot is
    evidence for its original address.

    * Identical ``(value, weight)`` evidence repeated at one address counts
      exactly once, however many shipments carried it.
    * Distinct ``(value, weight)`` evidence at the same address is a conflict;
      the head reports ``conflict`` with the full evidence trail and can never
      produce a downloadable gain.
    * A part counts as arrived only when it owns at least one live address;
      fragments whose slots are all mask-closed are padding and do not arrive.
    """

    def __init__(self, spec):
        self.spec = spec
        # (part, index) -> {(value, weight): [shipment, ...]}
        self.addresses: dict[tuple[int, int], dict[tuple[int, int], list[str]]] = {}
        self._exact_fragments: set[tuple[str, str]] = set()
        self.accepted_fragments = 0

    def take(self, fragment):
        if fragment.head != self.spec.code:
            raise ValueError('fragment assigned to wrong head')
        exact_identity = (fragment.shipment, fragment.digest)
        if exact_identity in self._exact_fragments:
            return False
        self._exact_fragments.add(exact_identity)
        self.accepted_fragments += 1
        for slot in fragment.slots:
            if not slot.live:
                continue
            groups = self.addresses.setdefault((fragment.part, slot.index), {})
            evidence = (slot.value, slot.weight)
            shipments = groups.setdefault(evidence, [])
            if fragment.shipment not in shipments:
                shipments.append(fragment.shipment)
        return True

    def conflict_details(self):
        conflicts = []
        for (part, index), groups in sorted(self.addresses.items()):
            if len(groups) <= 1:
                continue
            evidence = [
                {'value': value, 'weight': weight, 'shipments': list(shipments)}
                for (value, weight), shipments in sorted(groups.items())
            ]
            conflicts.append({
                'head': self.spec.code,
                'part': part,
                'index': index,
                'address': f'{self.spec.code}:{part}:{index}',
                'evidence': evidence,
            })
        return tuple(conflicts)

    def _evidence_totals(self):
        # One contribution per distinct evidence reading at each address. When
        # the head is conflict-free every address has a single reading, so this
        # is exactly the read-once physical-slot total.
        totals = Totals()
        for groups in self.addresses.values():
            for (value, weight) in groups:
                totals = totals.merge(Totals(value * weight, weight, 1))
        return totals

    def report(self):
        conflicts = self.conflict_details()
        arrived_parts = {part for part, _index in self.addresses}
        missing = tuple(part for part in range(self.spec.parts) if part not in arrived_parts)
        totals = self._evidence_totals()
        address_count = len(self.addresses)
        if conflicts:
            return HeadReport(
                self.spec.code, 'conflict', None, missing, totals, False,
                addresses=address_count, conflicts=conflicts,
            )
        if missing:
            return self.unavailable('missing-fragments', missing, totals, address_count)
        if totals.live < self.spec.min_live:
            return self.unavailable('insufficient-samples', (), totals, address_count)
        rounded = nearest_even(totals.numerator, totals.denominator)
        gain = min(self.spec.maximum, max(self.spec.minimum, rounded))
        return HeadReport(
            self.spec.code, 'ready', gain, (), totals, gain != rounded,
            addresses=address_count, conflicts=(),
        )

    def unavailable(self, reason, missing, totals=None, address_count=0):
        return HeadReport(
            self.spec.code, reason, None, missing,
            totals or Totals(), False, addresses=address_count, conflicts=(),
        )
