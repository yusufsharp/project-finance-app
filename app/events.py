import os
import time

import pika
from prometheus_client import Counter, start_http_server

queue = 'operation.created'
events = Counter('kopilka_events', 'Confirmed events', ['action'])


def listen(publish=None):
    events.labels("sent" if publish else "received")
    start_http_server(9101, addr='0.0.0.0')
    credentials = pika.PlainCredentials('finance', os.environ['MQ_PASSWORD'])
    peers = [pika.ConnectionParameters(f'10.72.3.{i}', credentials=credentials,
             socket_timeout=2, blocked_connection_timeout=5) for i in (10, 11, 12)]
    while True:
        try:
            with pika.BlockingConnection(peers) as connection:
                channel = connection.channel()
                channel.queue_declare(queue, durable=True, arguments={'x-queue-type': 'quorum'})
                if publish:
                    channel.confirm_delivery()
                    while True:
                        publish(channel)
                        connection.process_data_events(time_limit=1)
                else:
                    for method, _, body in channel.consume(queue):
                        print(f"Получено событие {queue} {int(body)}")
                        events.labels('received').inc()
                        channel.basic_ack(method.delivery_tag)
        except Exception as error:
            print('Обработчик повторит попытку:', type(error).__name__)
            time.sleep(2)


if __name__ == '__main__':
    listen()
