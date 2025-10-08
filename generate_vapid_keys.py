#!/usr/bin/env python3
"""
Generate VAPID keys for Push Notifications
Run this once to generate your keys, then save them securely
"""

import json

try:
    from py_vapid import Vapid
    from cryptography.hazmat.primitives import serialization
    
    vapid = Vapid()
    vapid.generate_keys()
    
    # Get keys properly serialized
    # For public key
    public_key_bytes = vapid.public_key.public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint
    )
    import base64
    public_key = base64.urlsafe_b64encode(public_key_bytes).decode('utf-8').rstrip('=')
    
    # For private key
    private_key_bytes = vapid.private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption()
    )
    private_key = private_key_bytes.decode('utf-8')
    
    print("=" * 60)
    print("VAPID Keys Generated Successfully!")
    print("=" * 60)
    print("\nPublic Key (use in base.html):")
    print(public_key)
    print("\nPrivate Key (use in app.py - KEEP SECRET!):")
    print(private_key)
    print("\n" + "=" * 60)
    print("IMPORTANT:")
    print("1. Copy the Public Key to base.html (const publicKey = '...')")
    print("2. Copy the Private Key to app.py (vapid_private_key = '...')")
    print("3. NEVER share your Private Key!")
    print("4. Store these keys securely (e.g., environment variables)")
    print("=" * 60)
    
    # Save to file for reference
    with open('vapid_keys.json', 'w') as f:
        json.dump({
            'public_key': public_key,
            'private_key': private_key
        }, f, indent=2)
    
    print("\nKeys also saved to: vapid_keys.json")
    print("(Remember to add this file to .gitignore!)")
    
except ImportError:
    print("Error: py-vapid not installed")
    print("Run: pip install pywebpush")
except Exception as e:
    print(f"Error generating keys: {e}")
    import traceback
    traceback.print_exc()
