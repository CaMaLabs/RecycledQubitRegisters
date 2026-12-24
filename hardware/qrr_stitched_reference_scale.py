"""Extend the verified generic reference-entangled adder diagnostic to five bits."""
from qrr_stitched_reference_audit import audit

if __name__=='__main__':
    for b in (1,2,3,5):
        audit(5,b)
