from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).parent/'src'))
from rc_converter.app import main
main()
