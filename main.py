from app import create_app, open_browser
import threading

if __name__ == '__main__':
    # This file serves as an alias entry point to start the Flask Web Application.
    # No Desktop GUI will be created. The application will open directly in the browser.
    
    flask_app = create_app()
    threading.Timer(1.5, open_browser).start()
    flask_app.run(host='127.0.0.1', port=5000, debug=False)
