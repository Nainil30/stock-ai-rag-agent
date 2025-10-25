"""
Test environment setup and basic tests.
"""

import unittest
import sys
import os

# Add the project root to the Python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

class TestEnvironment(unittest.TestCase):
    """Test cases for environment setup."""
    
    def test_imports(self):
        """Test that all modules can be imported."""
        try:
            from agents.data_agent import DataAgent
            from agents.summary_agent import SummaryAgent
            from config.settings import API_KEY, DATA_DIR
            self.assertTrue(True)
        except ImportError as e:
            self.fail(f"Import failed: {e}")
    
    def test_directories_exist(self):
        """Test that required directories exist."""
        from config.settings import DATA_DIR, RAW_DATA_DIR, PROCESSED_DATA_DIR
        
        self.assertTrue(os.path.exists(DATA_DIR))
        self.assertTrue(os.path.exists(RAW_DATA_DIR))
        self.assertTrue(os.path.exists(PROCESSED_DATA_DIR))

if __name__ == '__main__':
    unittest.main() 