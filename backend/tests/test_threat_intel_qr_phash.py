from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from ai_engine.ocr.qr_detector import scan_qr_codes
from forensics.hashing.perceptual_hash import compute_perceptual_hashes, hamming_distance, similarity_score
from threat_intelligence.threat_engine import analyze_threat_intelligence


class ThreatIntelQrPhashTests(unittest.TestCase):
    def test_perceptual_hash_tolerates_resize_and_jpeg_recompression(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = Image.new("RGB", (256, 256), color=(240, 240, 240))
            draw = ImageDraw.Draw(img)
            draw.rectangle((20, 20, 140, 220), fill=(25, 45, 90))
            draw.ellipse((130, 60, 235, 190), fill=(210, 80, 40))

            png_path = root / "orig.png"
            jpg_path = root / "recompressed.jpg"
            other_path = root / "unrelated.png"

            img.save(png_path, format="PNG")
            img.resize((160, 160), Image.Resampling.BILINEAR).save(jpg_path, format="JPEG", quality=70)

            unrelated = Image.new("RGB", (256, 256), color=(20, 20, 20))
            udraw = ImageDraw.Draw(unrelated)
            udraw.rectangle((140, 20, 240, 240), fill=(245, 245, 245))
            unrelated.save(other_path, format="PNG")

            h1 = compute_perceptual_hashes(png_path)
            h2 = compute_perceptual_hashes(jpg_path)
            h3 = compute_perceptual_hashes(other_path)

            self.assertEqual(h1["status"], "HASH_COMPUTED")
            self.assertLessEqual(hamming_distance(h1["dhash"], h2["dhash"]), 6)
            self.assertGreaterEqual(similarity_score(h1["dhash"], h2["dhash"]), 0.9)
            self.assertGreater(hamming_distance(h1["dhash"], h3["dhash"]), 10)

    def test_qr_detector_extracts_encoded_url_when_encoder_available(self):
        if not hasattr(cv2, "QRCodeEncoder"):
            self.skipTest("OpenCV QRCodeEncoder not present in this build.")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "quishing.png"
            encoder = cv2.QRCodeEncoder.create()
            mat = encoder.encode("https://bit.ly/3test-quish")
            bordered = cv2.copyMakeBorder(mat, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=255)
            resized = cv2.resize(bordered, (300, 300), interpolation=cv2.INTER_NEAREST)
            cv2.imwrite(str(path), resized)

            res = scan_qr_codes(path)
            self.assertEqual(res["status"], "QR_SCAN_COMPLETED")
            self.assertGreaterEqual(res["qr_count"], 1)
            self.assertIn("https://bit.ly/3test-quish", res["extracted_urls"])
            self.assertTrue(res["has_url_qr"])

    def test_threat_intel_flags_homograph_typosquatting_and_scam_taxonomy(self):
        result = analyze_threat_intelligence(
            urls=[
                "https://paypa1-verify-secure.xyz/login?redirect=http://evil.tk",
                "https://xn--pple-43d.com/signin",
            ],
            text="URGENT KYC ALERT: Enter your OTP and UPI PIN now to claim refund.",
        )
        self.assertEqual(result["engine_mode"], "OFFLINE_HEURISTIC_AND_TAXONOMY_INTEL")
        self.assertFalse(result["calibrated"])
        self.assertEqual(result["threat_tier"], "HIGH")
        self.assertIn("paypal", result["spoofed_brands"])
        self.assertTrue(any(m["taxonomy_id"] == "SCAM-OTP-CREDENTIAL" for m in result["scam_taxonomies"]))
        self.assertIn("T1656", result["mitre_attack_techniques"])


if __name__ == "__main__":
    unittest.main()
